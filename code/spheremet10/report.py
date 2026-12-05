"""Write the first-run report from the fixed test outputs."""
from .climate import OUT
from met10min_lakehouse.lake import read_json

def main():
    reports={task:read_json(OUT/f"{task}_benchmark.json") for task in ("solar","wind")}
    doc = [
        "# SphereMet-10 首轮 GPU 对照实验", "",
        "RTX 5080 物理卡 6。每个任务独立按空间折训练，使用快照 s0001 和 Gold 清单锁定的数据。"
        "本轮采用 32 维、1 层、4 头、14 小时上下文、3 epoch 与种子 42。"
        "每站训练和验证随机抽样上限分别为 1,200 和 500 窗，测试读取该折所有合格窗口。", "",
        "## 测试集结果", "",
        "各任务三种方法使用相同的整点锚和目标。任何被评分的变量须具备四个内圈有效整点。"
        "GHI 点误差只计 cos(天顶角)>0.05 的中间槽，爬坡只计两端均有效且均满足白天阈值的连续 10 分钟对。"
        "风速全天评分。爬坡指标为变化量绝对误差，Q95/Q99 对同一误差分布取分位。"
        "确定性基线的 CRPS 等于绝对误差。神经模型 CRPS 用 0.1–0.9 分位数、常数尾部及梯形积分近似。", "",
        "B0 直接在原值上插值。B1 是当前设计书解析晴空与物理边界版本，"
        "GHI 含日地距离和海拔修正、单一白天锚的晨昏处理与晴空指数上限。风速 B1 使用非负线性。"
        "B1 口径与此前完整站日 Gold 基线有差异。", "",
        "| 变量（单位） | 方法 | 目标数 | 爬坡数 | MAE | RMSE | 爬坡 MAE | 爬坡 Q95 | 爬坡 Q99 | CRPS |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for task,run in reports.items():
        unit="白天 GHI（W/m²）" if task=="solar" else "风速（m/s）"
        for label,row in run["metrics"].items():
            metric=" | ".join(f'{row[k]:.4f}' for k in ("mae","rmse","ramp_mae","q95","q99","crps"))
            doc.append(f"| {unit} | {label} | {row['targets']:,} | {row['ramps']:,} | {metric} |")
    doc += ["","DNI 和 DHI 为太阳模型辅助通道，在同一冻结测试折中分别使用其可用标签和锚点。","",
            "| 变量（W/m²） | 方法 | 目标数 | 爬坡数 | MAE | RMSE | 爬坡 MAE | 爬坡 Q95 | 爬坡 Q99 | CRPS |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for variable,metrics in reports["solar"].get("supplementary_solar",{}).items():
        for label,row in metrics.items():
            numbers=" | ".join(f'{row[k]:.4f}' for k in ("mae","rmse","ramp_mae","q95","q99","crps"))
            doc.append(f"| {variable} | {label} | {row['targets']:,} | {row['ramps']:,} | {numbers} |")
    doc += ["","## 训练曲线和版本","",
            "| 任务 | 划分 ID | 训练/验证/测试窗 | GPU 训练和验证（秒） | 总墙钟（秒） | 检查点 |",
            "|---|---|---:|---:|---:|---|"]
    for task,r in reports.items():
        doc.append(f"| {task} | `{r['split_id']}` | {r['train_windows']:,} / {r['validation_windows']:,} / {r['test_windows']:,} | "
                   f"{r['fit_seconds']:.1f} | {r['wall_seconds']:.1f} | [{r['checkpoint']}]({r['checkpoint']}) |")
    doc += ["","以验证集 MAE 选择每个任务的检查点，随后评估固定测试折。重算评分时固定模型与样本，校正 B1 的爬坡端点为三法共享的实测锚。跨任务的误差不合并。","",
            "| 任务 | Epoch | 训练损失 | 验证 MAE | 验证 B0 MAE | 验证 B1 MAE |",
            "|---|---:|---:|---:|---:|---:|"]
    for task,r in reports.items():
        for row in r["curve"]:
            doc.append(f"| {task} | {row['epoch']} | {row['train_loss']:.5f} | {row['validation_mae']:.4f} | "
                       f"{r['validation_baselines']['B0']['mae']:.4f} | {r['validation_baselines']['B1']['mae']:.4f} |")
    doc += [
        "", "## 验收与实现范围", "",
        "- 通过任务指定六项测试，并额外测试停止梯度。整点保持实测值，夜间内部三辐照严格为零。"
        "精确整点、夜间零和触碰物理边界时允许分位数重合；未触边内部测试严格递增。"
        "对有夜间传感器偏移的整点，以原观测硬锚优先。", "",
        "- 87 站柯本旁表源自 WorldClim 1970–2000 裕度和 Beck V3 1991–2020 参考类别，10 个海洋站标 0。"
        "6 个陆地或沿岸站用邻近有效 Beck 栅格，最远为 Neumayer 约 6.12 km。气候类别正常期覆盖 2020，属于公开静态背景。"
        "此结果用于离线空间泛化，未验证严格历史可用性。", "",
        "- 本轮运行静态先验球面网格（Level 2）和单站异步路径，未实现同步多站 S2M2S、流轨迹头或文本臂。"
        "时相采用 12 维子集，近零条件仿射、物理分组和轴向注意力均为紧凑首轮实现。"
        "模型使用九个观测通道，主指标评白天 GHI 和风速；辅助 DNI/DHI 只报告同一测试折，跨全部来源显著改善与流采样里程碑仍未验证。", "",
        "- Gold 与 Silver 按时间戳核对后构造窗口，所有中间观测只用于损失和评估。外圈缺失保持掩码。"
        "白天筛样不要求完整观测站日，正式训练含每站的夜间和白天。", "",
        "复跑参数与证据见 [日志](first_run_gpu.log)、[太阳指标 JSON](solar_benchmark.json)、[风指标 JSON](wind_benchmark.json) 和 [气候来源](climate_provenance.json)。",
    ]
    (OUT/"first_run_report.md").write_text("\n".join(doc)+"\n")

if __name__=="__main__":
    main()
