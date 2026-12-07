# SphereClimate-10 & GlobalMet-10（中文说明）

> **English Version**: [README.md](README.md) · **Data Card**: [DATA_CARD.md](DATA_CARD.md) · **在线交互官网**: [yonganzhang.github.io/SphereClimate-10](https://yonganzhang.github.io/SphereClimate-10/)

**逐小时气象掩盖了极端爬坡，我们将全球视角推进至 10 分钟尺度。**

**SphereClimate-10** 首次构建了覆盖全球 **477 个地面与海洋台站、7 大国际观测网**的原生 10 分钟气象实测基准（`GlobalMet-10-Obs`），并提出无极点二十面体球面物理引导生成引擎（`SphereClimate-10`），将逐小时全球气象预报精准还原为面向新能源电网的 **10 分钟高频动态**（`GlobalMet-10-Rec`），同时通过解析晴空布朗桥严格保证**夜间太阳辐射零泄漏**。

---

## 核心资源导航

- **独立交互式官网（58,320 格点全球误差地图 + 晴空物理沙盒）**：https://yonganzhang.github.io/SphereClimate-10/
- **1080p 科研逻辑解说视频（英音 + 中英双语字幕）**：https://github.com/YonganZhang/SphereClimate-10/releases/download/v1.0.0/sphereclimate10-logic.mp4
- **数据卡片与合规说明**：[DATA_CARD.md](DATA_CARD.md)
- **Figshare 预留永久 DOI**：`10.6084/m9.figshare.35232337`（审稿期预留，正式发表后激活）

## 核心创新

1. **GlobalMet-10-Obs 全球 10 分钟实测基准**：统一整编 7 大国际观测网（441 站 CF-1.8 开放核心 + 36 站 WRMC BSRN 合规 DOI 拉取包），配 5 位无损质控标记。
2. **SphereClimate-10 球面物理生成引擎**：耦合无极点二十面体球面图网络、气候地形条件调制（Bi-FiLM）、解析晴空布朗桥与两步 Heun 流匹配，兼顾全球泛化与物理守恒。
3. **GlobalMet-10-Rec 面向电网的 10 分钟全球重建**：基于公开 NOAA GFS 逐小时预报生成全球 1° × 1° 10 分钟气象与风光爬坡场。

## 开源许可

本仓库代码与冻结权重采用 **MIT License**；上游气象观测数据严格遵循各自开源协议（CC0 / CC-BY-4.0 / PDL-1.0 / WRMC BSRN 非二传条款），详见 [DATA_CARD.md](DATA_CARD.md)。
