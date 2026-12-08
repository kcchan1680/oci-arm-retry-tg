import oci
import os
import time
import datetime
import json
import urllib.request
import urllib.parse

# ╔══════════════════════════════════════════════════════╗
# ║  Target : VM.Standard.A1.Flex (ARM)                  ║
# ║  Spec   : 2 OCPU / 12 GB RAM / 100 GB disk (default) ║
# ║  Arch   : ARM (Ampere)                               ║
# ║  Tier   : Oracle Always Free                         ║
# ║  OS     : Canonical Ubuntu 24.04 (UBUNTU_VERSION)    ║
# ╚══════════════════════════════════════════════════════╝

# ─── Configuration ───────────────────────────────────────
INSTANCE_NAME = "arm-server"
UBUNTU_VERSION = "24.04"  # OS for the new instance: "24.04" (default), "26.04" or "22.04"
ARM_OCPUS = 2
ARM_MEMORY_IN_GBS = 12
BOOT_VOLUME_SIZE_IN_GBS = 100
RETRY_INTERVAL = 90  # seconds
# ────────────────────────────────────────────────────────

# ─── OCI Authentication ──────────────────────────────────
# [Local] Create a config file at ~/.oci/config (format: see README.md)
#   key_file            -> your OCI API private key (.pem)
#   ssh_public_key_file -> your SSH public key (.pub), installed on the new instance
#
# [GitHub Actions] No config file needed
#   The workflow auto-creates it from GitHub Secrets — see README.md
# ────────────────────────────────────────────────────────
config = oci.config.from_file()

# Resources are created in the tenancy (root compartment) from the OCI config
COMPARTMENT_ID = config["tenancy"]


def load_ssh_public_key():
    """Read the SSH public key from the file set by ssh_public_key_file in the OCI config."""
    path = config.get("ssh_public_key_file")
    if not path:
        raise SystemExit(
            "No SSH public key: add ssh_public_key_file=<path to your .pub file> to your OCI config "
            "(GitHub Actions: add the OCI_SSH_PUBLIC_KEY GitHub Secret)."
        )
    path = os.path.expanduser(path)
    try:
        with open(path, encoding="utf-8-sig") as f:  # utf-8-sig also strips a BOM added by Notepad
            key = f.read().strip()
    except OSError as e:
        raise SystemExit(f"Cannot read SSH public key file {path}: {e}")
    if not key:
        raise SystemExit(
            f"SSH public key file is empty: {path} "
            "(GitHub Actions: check the OCI_SSH_PUBLIC_KEY GitHub Secret)."
        )
    if "PRIVATE KEY" in key:
        raise SystemExit(
            f"{path} is a private key. Point ssh_public_key_file to your .pub file "
            "(GitHub Actions: put the .pub contents in the OCI_SSH_PUBLIC_KEY GitHub Secret)."
        )
    return key


SSH_PUBLIC_KEY = load_ssh_public_key()


def send_telegram(text):
    """Send a Telegram message. Silent no-op if no bot is configured.

    Reads TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID from the environment
    (GitHub Actions: pass them from repository Secrets). Never raises:
    a notification failure must not stop the retry loop or mask success.
    """
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        return
    try:
        data = urllib.parse.urlencode(
            {"chat_id": chat_id, "text": text, "disable_web_page_preview": True}
        ).encode("utf-8")
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data=data,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            resp.read()
        print("📨 Telegram notification sent")
    except Exception as e:
        print(f"⚠️ Telegram notification failed (instance was still created): {e}")


def get_public_ip(instance_id, tries=6, delay=10):
    """Best-effort lookup of the instance's public IP. Returns '' if not ready yet."""
    try:
        compute = oci.core.ComputeClient(config)
        network = oci.core.VirtualNetworkClient(config)
        for _ in range(tries):
            attachments = compute.list_vnic_attachments(
                COMPARTMENT_ID, instance_id=instance_id
            ).data
            for att in attachments:
                if att.vnic_id:
                    vnic = network.get_vnic(att.vnic_id).data
                    if vnic.public_ip:
                        return vnic.public_ip
            time.sleep(delay)
    except Exception as e:
        print(f"⚠️ Could not look up public IP yet: {e}")
    return ""


def get_availability_domain():
    identity = oci.identity.IdentityClient(config)
    ads = identity.list_availability_domains(COMPARTMENT_ID).data
    return ads[0].name


def get_ubuntu_arm_image():
    compute = oci.core.ComputeClient(config)
    images = compute.list_images(
        COMPARTMENT_ID,
        operating_system="Canonical Ubuntu",
        operating_system_version=UBUNTU_VERSION,
        shape="VM.Standard.A1.Flex",
        sort_by="TIMECREATED",
        sort_order="DESC",
    ).data
    if not images:
        raise Exception(f"Ubuntu {UBUNTU_VERSION} ARM image not found")
    return images[0].id


def create_vcn_and_subnet():
    network = oci.core.VirtualNetworkClient(config)
    # Read-only lookups retry temporary errors (timeouts, 429, 5xx) with the SDK's
    # default strategy, so a brief OCI hiccup at startup doesn't stop the script.
    # Wrong OCIDs or keys (401/404) are not retried and still fail immediately.
    retry = oci.retry.DEFAULT_RETRY_STRATEGY

    # Check if VCN already exists
    vcns = network.list_vcns(
        COMPARTMENT_ID, display_name="retry-vcn", retry_strategy=retry
    ).data
    if vcns:
        vcn = vcns[0]
        print(f"Using existing VCN: {vcn.id}")
    else:
        vcn = network.create_vcn(
            oci.core.models.CreateVcnDetails(
                compartment_id=COMPARTMENT_ID,
                display_name="retry-vcn",
                cidr_block="10.0.0.0/16",
            )
        ).data
        print(f"Created VCN: {vcn.id}")

        # Create Internet Gateway
        ig = network.create_internet_gateway(
            oci.core.models.CreateInternetGatewayDetails(
                compartment_id=COMPARTMENT_ID,
                vcn_id=vcn.id,
                display_name="retry-ig",
                is_enabled=True,
            )
        ).data

        # Update route table to allow outbound traffic
        network.update_route_table(
            vcn.default_route_table_id,
            oci.core.models.UpdateRouteTableDetails(
                route_rules=[
                    oci.core.models.RouteRule(
                        destination="0.0.0.0/0",
                        network_entity_id=ig.id,
                    )
                ]
            ),
        )

        # Open inbound ports: SSH / HTTP / HTTPS (add more ports to this list if needed)
        security_lists = network.list_security_lists(
            COMPARTMENT_ID, vcn_id=vcn.id, retry_strategy=retry
        ).data
        if security_lists:
            existing_egress = security_lists[0].egress_security_rules
            new_ingress = []
            for port in [22, 80, 443]:
                new_ingress.append(
                    oci.core.models.IngressSecurityRule(
                        protocol="6",
                        source="0.0.0.0/0",
                        tcp_options=oci.core.models.TcpOptions(
                            destination_port_range=oci.core.models.PortRange(
                                min=port, max=port
                            )
                        ),
                    )
                )
            network.update_security_list(
                security_lists[0].id,
                oci.core.models.UpdateSecurityListDetails(
                    ingress_security_rules=new_ingress,
                    egress_security_rules=existing_egress,
                ),
            )

    # Check if subnet already exists
    subnets = network.list_subnets(
        COMPARTMENT_ID, vcn_id=vcn.id, display_name="retry-subnet", retry_strategy=retry
    ).data
    if subnets:
        subnet = subnets[0]
        print(f"Using existing subnet: {subnet.id}")
    else:
        subnet = network.create_subnet(
            oci.core.models.CreateSubnetDetails(
                compartment_id=COMPARTMENT_ID,
                vcn_id=vcn.id,
                display_name="retry-subnet",
                cidr_block="10.0.0.0/24",
                prohibit_public_ip_on_vnic=False,
            )
        ).data
        print(f"Created subnet: {subnet.id}")

    return subnet.id


def try_create_instance(subnet_id, ad_name, image_id):
    compute = oci.core.ComputeClient(config)
    instance = compute.launch_instance(
        oci.core.models.LaunchInstanceDetails(
            compartment_id=COMPARTMENT_ID,
            display_name=INSTANCE_NAME,
            availability_domain=ad_name,
            shape="VM.Standard.A1.Flex",
            shape_config=oci.core.models.LaunchInstanceShapeConfigDetails(
                ocpus=ARM_OCPUS,
                memory_in_gbs=ARM_MEMORY_IN_GBS,
            ),
            source_details=oci.core.models.InstanceSourceViaImageDetails(
                image_id=image_id,
                boot_volume_size_in_gbs=BOOT_VOLUME_SIZE_IN_GBS,
            ),
            create_vnic_details=oci.core.models.CreateVnicDetails(
                subnet_id=subnet_id,
                assign_public_ip=True,
            ),
            metadata={"ssh_authorized_keys": SSH_PUBLIC_KEY},
        )
    ).data
    return instance


def main():
    print("Initializing network configuration...")
    subnet_id = create_vcn_and_subnet()

    print("Fetching availability domain...")
    ad_name = get_availability_domain()
    print(f"AD: {ad_name}")

    print(f"Fetching Ubuntu {UBUNTU_VERSION} ARM image...")
    image_id = get_ubuntu_arm_image()
    print(f"Image ID: {image_id}")

    attempt = 0
    while True:
        attempt += 1
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        print(f"\n[{now}] Attempt #{attempt} to create instance...")

        try:
            instance = try_create_instance(subnet_id, ad_name, image_id)
            print(f"\n✅ Success! Instance created")
            print(f"   ID: {instance.id}")
            print(f"   State: {instance.lifecycle_state}")
            print(f"   Check Oracle Cloud Console for the public IP")
            print("Looking up public IP (may take a minute)...")
            public_ip = get_public_ip(instance.id)
            if public_ip:
                print(f"   Public IP: {public_ip}")
            send_telegram(
                "✅ Oracle ARM 搶到啦！\n\n"
                f"機器：{INSTANCE_NAME}\n"
                f"地區：{config.get('region')}（新加坡）\n"
                f"規格：VM.Standard.A1.Flex，{ARM_OCPUS} OCPU / {ARM_MEMORY_IN_GBS} GB RAM\n"
                f"系統：Ubuntu {UBUNTU_VERSION}\n"
                f"Instance ID：{instance.id}\n"
                f"Public IP：{public_ip or '未即時攞到，請去 OCI Console 睇'}\n"
                + (f"SSH：ssh -i <你嘅 SSH 私鑰> ubuntu@{public_ip}\n" if public_ip else "")
                + "\n下一步：\n"
                "1. 去 GitHub Actions 確認 workflow 已停用\n"
                "2. 去 OCI Console 睇 IP，SSH 入去更新系統\n"
                "3. 去 Billing 睇吓係咪 $0，確認冇超出 Always Free\n"
                "4. 唔好畀部機完全閒置成個星期，Oracle 會收返"
            )
            break
        except oci.exceptions.ServiceError as e:
            if "Out of host capacity" in str(e) or "capacity" in str(e).lower():
                print(f"❌ Out of capacity, retrying...")
            else:
                print(f"❌ API error: {e.message}, retrying...")
        except Exception as e:
            print(f"⚠️ Network timeout or other error, retrying... ({type(e).__name__})")

        time.sleep(RETRY_INTERVAL)


if __name__ == "__main__":
    main()
