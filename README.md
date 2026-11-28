# Pharma Congress Updates (药企顶级会议 Poster & Presentation 自动收集器)

自动巡检全球重点药企与 Biotech 官网公开的 **Scientific Publications / Posters & Presentations / Congress Materials** 页面，增量抓取最新顶级学术会议（ASCO、ESMO、WCLC、AACR、ASH、EHA、SABCS、SITC 等）的公开 PDF，自动规范命名并投递至 Google Drive (`VeraMed_Library/00_Inbox/`)，与 VeraMed 共享文献库无缝衔接，并支持飞书卡片变更通知。

## 特点
- **100% 公开合规**：仅采集药企官网公开直链与公开医学信息库，不绕过登录、HCP 执业认证或验证码。
- **配置驱动 + 插件化 Adapter**：标准官网在 [`sources.yaml`](sources.yaml) 新增数行配置即可接入；结构化门户（如第一三共 DataSource、BeOne MedInfo）使用专用 Adapter 精准解析会议与文档类型。
- **零 Git 脏提交**：增量去重状态保存在 Google Drive `VeraMed_Library/.pharma_congress_state/manifest.json`，不向仓库频繁提交状态文件。
- **PDF 真实性校验**：上传前严格校验 `%PDF` 文件头与内容大小，过滤失效页面或占位 HTML。

## 首批已验证数据源（`sources.yaml`，共 15 家）
| ID | 药企 | 公开入口 | Adapter |
|---|---|---|---|
| `daiichi_sankyo` | Daiichi Sankyo (第一三共) | DataSource Congresses (27+ 会议专栏) | `daiichi_sankyo` |
| `beone` | BeOne Medicines (百济神州) | BeOne MedInfo Congresses & Publications | `beone` |
| `nuvalent` | Nuvalent | Publications (Sanity CDN) | `sanity_publications` |
| `nuvation_bio` | Nuvation Bio | Scientific Publications | `html_pdf` |
| `legend_biotech` | Legend Biotech (传奇生物) | Conference Materials | `html_pdf` |
| `bicycle` | Bicycle Therapeutics | Science Publications | `html_pdf` |
| `ideaya` | IDEAYA Biosciences | Publications | `html_pdf` |
| `adaptimmune` | Adaptimmune | Scientific Publications | `html_pdf` |
| `immunocore` | Immunocore | Science Publications | `html_pdf` |
| `tg_therapeutics` | TG Therapeutics | MS/神经免疫 & 血液学 Publications | `html_pdf` |
| `avidity` | Avidity Biosciences | 神经肌肉 / RNA AOC Publications | `html_pdf` |
| `aadi` | Aadi Bioscience | 肿瘤 Publications & Abstracts | `html_pdf` |
| `karyopharm` | Karyopharm Therapeutics | 血液肿瘤 / 妇科肿瘤 Publications | `html_pdf` |
| `zymeworks` | Zymeworks | HER2 双抗 / ADC Publications | `html_pdf` |
| `tango_tx` | Tango Therapeutics | 合成致死 / PRMT5 Posters | `html_pdf` |

## 本地运行
```bash
pip install -r requirements.txt
# 仅探测不上传（Dry Run）
PYTHONPATH=src python -m pharma_congress --dry-run --min-year 2025

# 指定药企同步至 Google Drive
PYTHONPATH=src GDRIVE_TOKEN_FILE=~/.config/veramed/gdrive_token.json \
  python -m pharma_congress --sources daiichi_sankyo,beone --min-year 2025
```

## GitHub Actions 自动化
见 [`.github/workflows/daily-pharma-congress-sync.yml`](.github/workflows/daily-pharma-congress-sync.yml)，默认每天北京时间 07:00 自动巡检，支持在 Actions 页面手动 `workflow_dispatch` 按药企/年份/数量/Dry-Run 运行。

需配置的 Secrets：
- `GDRIVE_TOKEN_JSON`：Google Drive OAuth 2.0 token JSON（与 `NCCN_Guideline_Updates` 相同）
- `FEISHU_WEBHOOK_URL`（可选）：飞书群自定义机器人 Webhook
- `FEISHU_SECRET`（可选）：飞书机器人签名密钥
