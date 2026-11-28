# VeraMed Library Sync（医学指南 & 药企顶会资料统一自动同步器）

将两套 100% 公开合规的医学资料自动收集器整合在同一个仓库内，共享一套 Secrets 与 Google Drive 投递流水线，每天定时增量抓取并投递至 `VeraMed_Library/00_Inbox/`，由 VeraMed 后台自动识别归档，并支持飞书卡片变更通知。

## 包含两条独立定时流水线

| 模块 | GitHub Actions 工作流 | 定时（北京时间） | Google Drive 状态文件 | 资料范围 |
|---|---|---|---|---|
| **ASCO / ESMO 官方 OA 指南** (`src/guideline_sync`) | [daily-asco-esmo-sync.yml](.github/workflows/daily-asco-esmo-sync.yml) | 每天 06:30 | `.asco_esmo_state/manifest.json` | OpenAlex Content API + NIH PMC S3 双通道拉取 ASCO / ESMO 官方 Clinical Practice / Living Guidelines & Express Updates |
| **药企顶会 Poster / Oral / Presentation** (`src/pharma_congress`) | [daily-pharma-congress-sync.yml](.github/workflows/daily-pharma-congress-sync.yml) | 每天 07:00 | `.pharma_congress_state/manifest.json` | 15 家已验证公开药企/Biotech 官网（[`sources.yaml`](sources.yaml)），覆盖 ASCO / ESMO / WCLC / AACR / ASH / EHA / SABCS / ECTRIMS / AAN 等 |

## 首批 15 家已验证公开药企源（[`sources.yaml`](sources.yaml)）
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

## 统一 GitHub Secrets（只配一次）
- `GDRIVE_TOKEN_JSON`：Google Drive OAuth 2.0 token JSON
- `OPENALEX_API_KEY`：OpenAlex API Key（用于 ASCO / ESMO OA PDF 高速通道）
- `FEISHU_WEBHOOK_URL`（可选）：飞书群自定义机器人 Webhook
- `FEISHU_SECRET`（可选）：飞书机器人签名密钥

## 本地运行
```bash
pip install -r requirements.txt
pytest -v

# 1) ASCO + ESMO 指南 Dry-Run
PYTHONPATH=src python -m guideline_sync --dry-run --min-year 2023

# 2) 药企顶会 Poster / Oral Dry-Run
PYTHONPATH=src python -m pharma_congress --dry-run --min-year 2025
```
