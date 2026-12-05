"""Generate the M3.5 test report from completed immutable receipts."""
from .climate import OUT
from met10min_lakehouse.lake import read_json

def table(headers,rows):
    return "\n".join("| "+" | ".join(map(str,row))+" |" for row in [headers,["---"]*len(headers),*rows])

def main():
    root=OUT/"m3_5"
    previous={k:read_json(OUT/"m3"/k/"results.json") for k in ("solar","wind")}
    repaired={k:read_json(root/k/"results.json") for k in ("solar","wind","balanced")}
    assert repaired["balanced"]["split_id"]==previous["solar"]["identity"]["split_id"]
    tail_path=root/"solar"/"tail_mixture.json"
    tail=read_json(tail_path) if tail_path.exists() else None
    point_rows,flow_rows,notes=[],[],[]
    for task, channels in (("solar",("0","1","2")),("wind",("3",))):
        assert previous[task]["identity"]["split_id"]==repaired[task]["split_id"]
        for i in channels:
            var=("GHI (W/m²)","DNI (W/m²)","DHI (W/m²)","风速 (m/s)")[int(i)]
            m3=previous[task]["metrics"][i]
            nextp=repaired["balanced"]["metrics"][i]["SphereMet-10"] if task=="solar" else m3["SphereMet-10"]
            assert nextp["targets"]==m3["B0"]["targets"] and nextp["ramps"]==m3["B0"]["ramps"]
            for name,row in (("B0",m3["B0"]),("B1",m3["B1"]),("M3",m3["SphereMet-10"]),("M3.5",nextp)):
                point_rows.append([var,name,row["targets"],*(f'{row[k]:.4f}' for k in ("mae","rmse","ramp_mae","crps"))])
            d=previous[task]["distribution"][i]
            new=repaired[task]["scores"][i]
            for name,row,es,crps in (("实测",d["observed"],None,None),
                    ("B0",d["b0"],d["b0_energy"],m3["B0"]["crps"]),
                    ("B1",d["b1"],d["b1_energy"],m3["B1"]["crps"]),
                    ("M3 流",d["flow"],d["energy"],d["crps"]),
                    ("M3.5 流",new,new["energy"],new["crps"])):
                flow_rows.append([var,name,f'{row["q95"]:.4f}',f'{row["q99"]:.4f}',
                                  "—" if es is None else f"{es:.4f}","—" if crps is None else f"{crps:.4f}"])
            if new["energy_windows"]!=d["energy_windows"]:
                raise ValueError(f"Joint ramp support changed for {i}")
            if i=="0" and tail:
                mix=tail["test"]
                assert tail["split_id"]==repaired["solar"]["split_id"]
                assert mix["energy_windows"]==d["energy_windows"]
                flow_rows.append([var,"M3.5 流（尾部混合）",f"{mix['q95']:.4f}",f"{mix['q99']:.4f}",
                                  f"{mix['energy']:.4f}",f"{mix['crps']:.4f}"])
            if new["energy"]>=min(d["b0_energy"],d["b1_energy"]):
                notes.append(f"- {var} 的 M3.5 轨迹 Energy Score 仍高于最强确定性基线。")
            else:
                notes.append(f"- {var} 的 M3.5 轨迹 Energy Score 低于两条确定性基线。")
    doc=["# SphereMet-10 M3.5 定向修复","",
         "沿用 s0001 的 M3 空间留出折。轨迹实验独立冻结了太阳 Epoch 7 与风 Epoch 3 的点模型，"
         "从头训练新轨迹头。太阳点修复独立冻结同一骨干，仅训练 DNI/DHI 两个辅助残差头；"
         "GHI 的输出路径与权重保留。两个实验的轨迹与点输出分别归属各自检查点。","",
         "## 确定性与九分位点指标","",
         table(["变量","方法","目标数","MAE","RMSE","10 分钟爬坡 MAE","点 CRPS"],point_rows),"",
         "太阳只评分白天，风速全天。确定性 CRPS 等于 MAE。点模型的 CRPS 为九分位近似。","",
         "## 联合爬坡与极端分布","",
         table(["变量","方法","绝对爬坡 Q95","绝对爬坡 Q99","六步 Energy Score","点 CRPS"],flow_rows),"",
         "轨迹列使用 16 个八步样本，分位数统计绝对爬坡幅度。Energy Score 只评同一批六步齐全的窗，"
         "点 CRPS 使用 16 样本经验估计。零夜间约束只施加于内部槽，端点保留实测。","",*notes,"",
         "## 修复机制与验证选择","",
         "原 M3 流头依赖后期点模型，并以点 MAE 选择轨迹检查点；独立审计还发现放大尾部。"
         "代码在物理变量单位重建残差，推理没有额外乘一次晴空辐照。"
         "原设计的局地分位尺度在夹紧区间可能很小，训练归一化目标受截断，且缺少对尾部的验证校准。"
         "本轮以训练折 B0 绝对残差中位数限定局地尺度上下界，并用验证折选择缩放和流模型轮次。"
         "固定种子，目标为 Energy Score × (1 + Q95/Q99 的平均绝对对数比例偏差)。并行修复了多个因素，无法给出各自独立归因。","",
         "辅助点头以每通道有效观测平均后等权更新，并以固定验证折选择每通道残差缩放。"
         "零残差是显式候选，可回到 B1；GHI 保持冻结，验证选择无需牺牲 GHI。",""]
    for task in ("solar","wind"):
        r=repaired[task]
        doc.append(f"- {task} 流模型第 {r['flow_epoch']} 轮，冻结点模型第 {r['backbone_epoch']} 轮。"
                   f"验证选出的缩放为 { {k:v['scale'] for k,v in r['scores'].items()} }。"
                   f"[轨迹结果](m3_5/{task}/results.json) · [曲线](m3_5/{task}/curve.json) · [检查点](m3_5/{task}/flow.pt)")
    if tail:
        mix=tail["test"]
        v=tail["validation"]
        doc.append(f"- GHI 另做尾部混合试验。单尺度结果用于发现尾部偏窄，随后仅按验证折选择 "
                   f"14 条主体与 2 条尾部场景的缩放 {v['scale']}。验证优先要求两端分位偏差在 12% 内，再比 Energy Score。"
                   f"固定测试复评 Q95/Q99 为 {mix['q95']:.2f}/{mix['q99']:.2f}。"
                   "这是同一冻结测试折的第二次读取，作为探索性补充。[混合试验](m3_5/solar/tail_mixture.json)")
    r=repaired["balanced"]
    doc.append(f"- DNI/DHI 点模型选取第 {r['selected_epoch']} 轮，残差门分别为 {r['gates']}。"
               "[点结果](m3_5/balanced/results.json) · [曲线](m3_5/balanced/curve.json) · [检查点](m3_5/balanced/point.pt)")
    doc.extend(["","[测试日志](m3_5/verification.log)。本轮为单种子冻结划分结果。"])
    path=OUT/"m3_5_fix_report.md"
    path.write_text("\n".join(doc)+"\n")
    print(path)

if __name__=="__main__":
    main()
