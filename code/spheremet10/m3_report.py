"""Generate the M3 report only when both frozen evaluations have completed."""
from met10min_lakehouse.lake import read_json
from .climate import OUT

TASKS={"solar":("0","1","2"),"wind":("3",)}
NAMES=["白天 GHI (W/m²)","白天 DNI (W/m²)","白天 DHI (W/m²)","风速 (m/s)"]
METRICS=("mae","rmse","ramp_mae","q95","q99","crps")

def table(headers,rows):
    lines=[headers,["---"]*len(headers),*rows]
    return ["| "+" | ".join(map(str,row))+" |" for row in lines]

def main():
    runs={task:read_json(OUT/"m3"/task/"results.json") for task in TASKS}
    old={task:read_json(OUT/f"{task}_benchmark.json") for task in TASKS}
    smoke=[old["solar"]["metrics"],old["solar"]["supplementary_solar"]["dni_wm2"],
           old["solar"]["supplementary_solar"]["dhi_wm2"],old["wind"]["metrics"]]
    m2_dist_path=OUT/"m3"/"m2_ramp_distribution.json"
    m2_dist=read_json(m2_dist_path) if m2_dist_path.exists() else {}
    points,ramps,summary=[],[],[]
    gains_mae=[]
    excessive_tails=[]
    for task,variables in TASKS.items():
        run=runs[task]
        assert run["identity"]["split_id"]==old[task]["split_id"]
        for v in variables:
            rows=run["metrics"][v]
            previous=smoke[int(v)]["SphereMet-10"]
            assert all(row["targets"]==previous["targets"] and row["ramps"]==previous["ramps"] for row in rows.values())
            named=[("B0",rows["B0"]),("B1 修正物理锚",rows["B1"]),("M2",previous),("M3 中位数",rows["SphereMet-10"])]
            name=NAMES[int(v)]
            for label,row in named:
                points.append([name,label,f'{row["targets"]:,}',f'{row["ramps"]:,}',*(f"{row[k]:.4f}" for k in METRICS)])
            dist=run["distribution"][v]
            if dist["flow"]["q99"]>1.25*dist["observed"]["q99"]:
                excessive_tails.append(name)
            for key,label in (("observed","实测"),("b0","B0"),("b1","B1"),("median","M3 流检查点中位数"),("flow","M3 16 条轨迹")):
                stats=dist[key]
                energy=dist.get("energy" if key=="flow" else f"{key}_energy")
                ramps.append([name,label,f"{stats['q95']:.4f}",f"{stats['q99']:.4f}",
                    f"{energy:.4f}" if energy is not None else "—",
                    f"{dist['crps']:.4f}" if key=="flow" else "—",f"{dist['ramp_crps']:.4f}" if key=="flow" else "—",
                    f"{dist['flow_error']['q95']:.4f} / {dist['flow_error']['q99']:.4f}" if key=="flow" else "—"])
            if v in m2_dist:
                x=m2_dist[v]
                if x["ramp_count"]!=previous["ramps"]:
                    raise ValueError(f"M2 ramp support differs for {v}")
                ramps.append([name,"M2 中位数",f"{x['q95']:.4f}",f"{x['q99']:.4f}",f"{x['energy']:.4f}","—","—","—"])
            m3=rows["SphereMet-10"]
            ref=min((rows["B0"],rows["B1"]),key=lambda row:row["mae"])
            gain={k:100*(ref[k]-m3[k])/ref[k] for k in ("mae","rmse","ramp_mae")}
            gains_mae.append(gain["mae"])
            summary.append(f"- {name}相对 MAE 较低的基线，MAE {gain['mae']:+.2f}%、RMSE {gain['rmse']:+.2f}%、爬坡 MAE {gain['ramp_mae']:+.2f}%（正值代表误差下降）。"
                           f"相较 M2，MAE {100*(previous['mae']-m3['mae'])/previous['mae']:+.2f}%。"
                           f"流样本绝对爬坡 Q99 为 {dist['flow']['q99']:.4f}，实测 {dist['observed']['q99']:.4f}。")
    doc=["# SphereMet-10 M3 全量训练与轨迹评估","",
         "固定 s0001、gold-core-v1 和 M2 的空间留出测试折。两张 RTX 5080 各训一项，128 维、4 层、4 头、14 小时输入。",
         "每轮遍历所有合格窗。批大小 384，bf16 自动混合精度，种子 42。AdamW 从 0.0008 余弦退火至 0.00001，30–35 轮。第 25 轮开启流训练，轨迹损失只更新流头。"
         "点模型按完整验证折 MAE 选取，流模型从已开启流训练的轮次按点 MAE 选取。","",
         "## 主要结果","",*summary,"",
         "按照计划的 3% 点精度门槛判断是否需要升级。单留出折和单种子只提供幅度证据。","",
         "## 同目标点指标","",
         "修正 B1 保留 GHI 晴空指数，对 DNI/DHI 使用非负线性锚并约束夜间内部为零。"
         "爬坡误差是相邻 10 分钟变化量绝对误差。确定性 CRPS 等于 MAE，九分位数 CRPS 以常值尾部和梯形积分近似。",""]
    doc+=table(["变量","方法","目标","爬坡数","MAE","RMSE","爬坡 MAE","爬坡误差 Q95","爬坡误差 Q99","CRPS"],points)
    doc+=["","## 16 条轨迹的爬坡分布","",
          "幅度 Q95/Q99 对绝对爬坡取分位。末列为逐轨迹绝对爬坡误差分位。"
          "Energy Score 只评完整六步窗，用欧氏距离。点与爬坡 CRPS 采用 16 条轨迹经验分布。",""]
    doc+=table(["变量","方法","幅度 Q95","幅度 Q99","六步 Energy Score","点 CRPS","爬坡 CRPS","轨迹绝对误差 Q95 / Q99"],ramps)
    doc+=["","## 训练曲线与检查点",""]
    validation_path=OUT/"m3"/"validation_baselines.json"
    if validation_path.exists():
        references=read_json(validation_path)
        for task,entry in references.items():
            b0,b1=(entry["metrics"][label]["mae"] for label in ("B0","B1"))
            doc.append(f"- {task} 完整验证折的 B0 / B1 MAE 为 {b0:.4f} / {b1:.4f}。")
        doc.append("")
    for task,r in runs.items():
        i=r["identity"]
        doc.append(f"- {task}（{i['split_id']}），训练 {i['train_windows']:,} 窗、验证 {i['validation_windows']:,} 窗、测试 {r['test_windows']:,} 窗。"
                   f"完成 {len(r['curve'])} 轮，耗时 {sum(x['seconds'] for x in r['curve'])/60:.1f} 分钟。"
                   f"点模型第 {r['median_epoch']} 轮，流模型第 {r['flow_epoch']} 轮。"
                   f"[点模型](m3/{task}/best_point.pt) · [流模型](m3/{task}/best_flow.pt) · [曲线](m3/{task}/curve.json) · [完整结果](m3/{task}/results.json)")
        doc+=["",*table(["轮","训练损失","流损失","验证 MAE"],([x["epoch"],f'{x["train_loss"]:.6f}',
                        f'{x["flow_loss"]:.6f}',f'{x["val_mae"]:.6f}'] for x in r["curve"])),""]
    doc+=["[10 项验收日志](m3/verification.log)。端点保留实测值，夜间归零适用于内部待填槽。",
          "复跑入口为 python3 -m spheremet10.m3 --task solar --physical-gpu 6 或 --task wind --physical-gpu 7。"
          "调用前绑定 CUDA_VISIBLE_DEVICES，并将 spheremet10 的父目录加入 PYTHONPATH。"]
    doc+=["","## M4 前判断",""]
    if min(gains_mae)<3:
        doc.append("至少一个变量未过 3% 点精度门槛。先在验证折上复核物理残差、掩码和单变量分组误差，"
                   "并用同一整点输入和缺口复现 SAITS 与 CSDI，区分点模型不足、条件信息不足及概率模型失配。"
                   "比较联合爬坡时可补充变差函数评分，Energy Score 对相关结构的区分能力有限。"
                   "[SAITS 原论文](https://arxiv.org/abs/2202.08516) · "
                   "[CSDI 原论文](https://proceedings.neurips.cc/paper_files/paper/2021/hash/cfe8504bda37b575c70ee1a8276f3486-Abstract.html) · "
                   "[Scheuerer 与 Hamill 原论文](https://repository.library.noaa.gov/view/noaa/22327/noaa_22327_DS1.pdf)")
    else:
        doc.append("四个变量达到 3% 点精度门槛。先用冻结协议复现 M4 对照，并用多种子和跨站重复检查提升的稳定性。")
    if excessive_tails:
        doc.append("本轮轨迹出现明显过宽尾部（Q99 高于实测 25%）："
                   +"、".join(excessive_tails)+"。先在验证折用联合爬坡 Energy Score 和尾部覆盖率选流头，"
                   "将其条件固定在验证最优的点模型上，分别检验尺度下限和物理边界；保留本次测试分数作为起点。")
    path=OUT/"m3_full_run_report.md"
    path.write_text("\n".join(doc)+"\n")
    return path

if __name__=="__main__":
    print(main())
