# Development environment assessment (2026-12-11)

## What was inspected

The work was done in a cloud development container, **not on the owner's Windows laptop**. The laptop itself has not been inspected yet; see OPEN_QUESTIONS.md.

| Item | Found |
|---|---|
| Repository | `Ghotra-` contains the existing **Ghotra Transport TMS** (Node 22, dispatch + driver apps, UBL e-invoicing, mail, Twilio phone, push, an Anthropic-based assistant and an automation module "Atlas"). AURIX lives in `aurix/` and does not modify the TMS. |
| Container | Linux, 4 vCPU, 15 GiB RAM, no GPU, no microphone |
| Python | 3.13 |
| Node | 22 |
| PostgreSQL | 16 available (used for integration tests) |
| Docker | engine available; image pulls rate-limited by registries during this session |

## Implications

* The **TMS is a valuable future data source** for business and financial intelligence (orders, drivers, invoices). Integration should be read-only through an API key with its own scope (M6), never by sharing a database.
* Voice (M3) must be developed and benchmarked **on the laptop** (microphone, latency, Whisper model size). Nothing about audio can be validated in a cloud container.
* Local LLMs are not part of the plan until hardware is known: without a GPU with ≥ 8–12 GB VRAM, local models are too slow/weak for core reasoning, and the API is cheaper than buying one within the budget. Local models remain an option behind the provider interface.

## Laptop checklist (to fill in)

Run in PowerShell and paste the output into an issue or conversation:

```powershell
Get-ComputerInfo -Property OsName,OsVersion,CsProcessors,CsTotalPhysicalMemory
Get-CimInstance Win32_VideoController | Select Name,AdapterRAM
Get-PSDrive C | Select Used,Free
wsl --status; docker --version; python --version; node --version; git --version
```

Minimum for comfortable development: 16 GB RAM, 30 GB free disk, WSL2 + Docker Desktop. faster-whisper `small` runs acceptably on a modern CPU; `medium`/`large-v3` (better Punjabi) benefit from an NVIDIA GPU.
