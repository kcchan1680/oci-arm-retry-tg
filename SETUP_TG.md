# Oracle 新加坡 Always Free 搶機 — Public Repo + Telegram 版

已預設好，唔使再改程式：
- 地區：`ap-singapore-1`（新加坡，你嘅 home region）
- 機型：`VM.Standard.A1.Flex`，**2 OCPU / 12 GB RAM**，Ubuntu 24.04，100 GB boot volume
- 機器名：`arm-server`
- 每 90 秒試一次，每個 Job 跑約 330 分鐘，超時自動接力下一個 Job
- Public repo：GitHub Actions 分鐘無限，唔會爆 Free Quota
- Telegram：搶到先通知你（有埋 Public IP 同 SSH 指令）；冇位唔會嘈你；設定錯先會另外通知你

來源：以 WendyChen330 / oci-arm-retry 為基礎，再加咗 Telegram 通知（成功時由 `oci_retry.py` 發送，設定錯時由 workflow 發送）。

---

## 第 1 步：開 Telegram Bot（約 5 分鐘）

1. 喺 Telegram 搵 `@BotFather`，按 `/newbot`，跟指示改名
2. 佢會畀你一串 token，格式似 `123456789:AAEhBOweik6ad9r_QXMENQjcrGbqCrK_anQ` —— 呢個就係 `TELEGRAM_BOT_TOKEN`
3. 搵返你新開嘅 bot，按 `/start`，同佢講一句嘢（例如 `hi`）
4. 喺瀏覽器開：`https://api.telegram.org/bot<你嘅 token>/getUpdates`
   - 搵 `chat` 入面嘅 `id`，例如 `123456789` —— 呢個就係 `TELEGRAM_CHAT_ID`
   - 如果搵唔到，確認你已經同個 bot 講過嘢，再開多次上面條 link
5. 試吓發訊息，確認收到先繼續：
   `https://api.telegram.org/bot<token>/sendMessage?chat_id=<chat_id>&text=test`
   - 收到 `test` 即係掂

⚠️ **Token 同 chat_id 千祈唔好貼喺呢個對話、唔好貼去公開地方，之後只係放去 GitHub Secrets。**

## 第 2 步：開 OCI API Key（約 5 分鐘）

1. 登入 OCI Console → 右上角 Profile → User settings
2. 左邊 My profile → 上方 Tokens and keys → Add API key
3. 揀 Generate API key pair → 下載 `.pem` 私鑰，妥善保存
4. 按 Add，畫面會出現設定文字，抄低：
   - `user`（`ocid1.user.oc1..…`）
   - `fingerprint`（`xx:xx:…`）
   - `tenancy`（`ocid1.tenancy.oc1..…`）
   - `region`：應該係 `ap-singapore-1`

## 第 3 步：準備 SSH Key（用嚟登入部 VM）

喺你部 Mac Terminal 做一次：

```bash
ssh-keygen -t ed25519 -f ~/.ssh/oci-arm-key -C "oci-arm"
```

會產生兩個檔案：
- `~/.ssh/oci-arm-key` —— 私鑰，登入用，**唔好畀人、唔好上傳去 GitHub**
- `~/.ssh/oci-arm-key.pub` —— 公鑰，之後要放去 GitHub Secrets（以 `ssh-ed25519 AAAA…` 開頭）

如果你之前喺 OCI 開機嗰陣已經有 SSH key pair，直接用返嗰對都得。

## 第 4 步：上傳呢個資料夾去你嘅 Public GitHub Repo

1. 去 GitHub 開一個新 repo，名例如 `oci-arm-retry-tg`，**一定要揀 Public**，唔好加 README / .gitignore
2. 將呢個資料夾入面嘅檔案（`oci_retry.py`、`.github/workflows/oci_retry.yml`、呢份說明等）上傳去嗰個 repo
   - 最簡單：喺 repo 頁按 `Add file` → `Upload files`，拖晒成個資料夾入去
   - 或者用 git push（如果你識用 git）
3. **唔好**上傳任何 `.pem`、`.key`、`.pub` 檔案，佢哋已經喺 `.gitignore` 入面

## 第 5 步：設定 8 個 GitHub Secrets

去你個 repo → Settings → Secrets and variables → Actions → New repository secret，逐個加：

| Secret 名 | 填咩 |
|---|---|
| `OCI_USER` | 第 2 步嘅 `user` |
| `OCI_FINGERPRINT` | 第 2 步嘅 `fingerprint` |
| `OCI_TENANCY` | 第 2 步嘅 `tenancy` |
| `OCI_REGION` | `ap-singapore-1` |
| `OCI_PRIVATE_KEY` | `.pem` 檔案**全部**內容，包括 `-----BEGIN PRIVATE KEY-----` 同 `-----END PRIVATE KEY-----` |
| `OCI_SSH_PUBLIC_KEY` | `.pub` 檔案**全部**內容，以 `ssh-` 開頭 |
| `TELEGRAM_BOT_TOKEN` | 第 1 步 BotFather 畀你嘅 token |
| `TELEGRAM_CHAT_ID` | 第 1 步攞到嘅 chat id（純數字） |

## 第 6 步：啟動

1. 去 repo → Actions 頁籤，第一次要按綠色掣 `I understand my workflows, go ahead and enable them`
2. 左邊揀 `OCI ARM Retry` → 右邊 `Run workflow` → 再按 `Run workflow`
3. 睇吓第一個 run 係咪綠色 / 運行中：
   - 如果頭幾分鐘就紅咗，多數係 Secrets 填錯，Telegram 會收到出錯通知，去 log 睇邊個 secret 有問題，修正後再按 Run workflow
   - 如果係「Out of capacity」係正常，佢會繼續每 90 秒試一次，唔會通知你

**一次只可以跑一個 workflow。唔好同時開 ARM 同 Micro。**

## 收到 Telegram 通知之後，要做咩？

通知會寫明機器名、Public IP、Instance ID 同 SSH 指令。

1. 去 GitHub Actions 確認 workflow 已經自動停用；如果見到 `Auto-disable failed`，手動去 Actions → OCI ARM Retry → `...` → Disable workflow
2. 去 OCI Console → Compute → Instances，確認部機係 `RUNNING`，抄低 Public IP
3. SSH 入去：
   ```bash
   ssh -i ~/.ssh/oci-arm-key ubuntu@<Public IP>
   ```
4. 入去之後先更新系統：
   ```bash
   sudo apt update && sudo apt upgrade -y
   ```
5. 去 OCI Billing → Cost Analysis，確認係 $0，規格係 2 OCPU / 12 GB，冇超出 Always Free
6. 喺 OCI VCN 安全清單同 Ubuntu `iptables` 開返你要用嘅 port（腳本預設已開 22 / 80 / 443）
7. **唔好畀部機完全閒置成個星期**，Oracle 會收返長期低使用率嘅免費機

## 如果搶極都搶唔到

- 正常，唔係程式壞咗，新加坡係出名難搶，有人要等幾日甚至幾星期
- 唔好將間隔改到每幾秒一次，會俾 Oracle 限流（429），90 秒已經係合理
- 唔好同時開兩個 workflow，會互相搶 quota 兼觸發 `TooManyRequests`
- 想停就去 Actions 頁 Disable workflow；想再搶就再按 Run workflow
