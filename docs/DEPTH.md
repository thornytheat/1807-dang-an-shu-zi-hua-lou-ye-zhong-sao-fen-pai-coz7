# 深度登记 · AI/ML

## 功能模块

| 模块 ID | 职责 | 算法与约束 | 核心实现 | 独立测试 |
| --- | --- | --- | --- | --- |
| M1 | volume_index · 单据规范校验、同版冲突隔离和来源对账 | 卷宗重扫单 | `src/scanproof/volume_index/service.py` | `tests/test_volume_index.py` |
| M2 | scanning_log · 按收件与标签成熟时点分别回放三套时间窗 | 卷宗重扫单 | `src/scanproof/scanning_log/service.py` | `tests/test_scanning_log.py` |
| M3 | page_probes · 按工艺派生指标、锁定训练窗口尺度和异常边界 | 卷宗重扫单 | `src/scanproof/page_probes/service.py` | `tests/test_page_probes.py` |
| M4 | missing_boost · 训练主模型、逐单推断并留存可追溯参数 | 卷宗重扫单 | `src/scanproof/missing_boost/service.py` | `tests/test_missing_boost.py` |
| M5 | scan_scorecard · 使用独立校准与留出窗，报告区间覆盖和历史基线 | 卷宗重扫单 | `src/scanproof/scan_scorecard/service.py` | `tests/test_scan_scorecard.py` |
| M6 | scanner_shift · 按历史分桶和工位构成报告分布变化 | 卷宗重扫单 | `src/scanproof/scanner_shift/service.py` | `tests/test_scanner_shift.py` |
| M7 | rescan_assignment · 按多条状态约束和可用容量形成处置单 | 卷宗重扫单 | `src/scanproof/rescan_assignment/service.py` | `tests/test_rescan_assignment.py` |
| M7b | rescan_assignment.redispatch · 在已签发安排上试算重派，锁定开扫占位、执行换单上限 | 卷宗重扫单 | `src/scanproof/rescan_assignment/redispatch.py` | `tests/test_redispatch.py` |
| M8 | accession_log · 原子签发、并发拦截和 CSV 守恒导出 | 卷宗重扫单 | `src/scanproof/accession_log/service.py` | `tests/test_accession_log.py` |
| M9 | scan_progress · 登记已开扫卷并产出开扫状态指纹 | 卷宗重扫单 | `src/scanproof/scan_progress/service.py` | `tests/test_scan_progress.py` |

## 陷阱登记

| TRAP | 输入情况 | 设计 | 实现 | 测试锚点 |
| --- | --- | --- | --- | --- |
| TRAP-14 | 同修订版本冲突 | 显式边界验证与可定位回执 | `src/scanproof/volume_index/service.py` | `tests/test_volume_index.py::test_revision_collision_quarantines_both` |
| TRAP-19 | 异常证据优先于容量条件 | 显式边界验证与可定位回执 | `src/scanproof/rescan_assignment/service.py` | `tests/test_rescan_assignment.py::test_rule_order_is_explicit_when_failures_overlap` |
| TRAP-23 | 迟到记录只有收件后才可见 | 显式边界验证与可定位回执 | `src/scanproof/scanning_log/service.py` | `tests/test_scanning_log.py::test_event_and_receipt_must_both_be_visible` |
| TRAP-24 | 分配总量与剩余容量守恒 | 显式边界验证与可定位回执 | `src/scanproof/rescan_assignment/service.py` | `tests/test_rescan_assignment.py::test_default_reservation_reconciles` |
| TRAP-32 | 恒定观测列稳健缩放 | 显式边界验证与可定位回执 | `src/scanproof/page_probes/service.py` | `tests/test_page_probes.py::test_zero_spread_is_well_defined` |
| TRAP-42 | 未来修订隔离 | 显式边界验证与可定位回执 | `src/scanproof/scanning_log/service.py` | `tests/test_scanning_log.py::test_future_correction_cannot_reach_training` |
| TRAP-43 | 空正例平均精确率 | 显式边界验证与可定位回执 | `src/scanproof/scan_scorecard/service.py` | `tests/test_scan_scorecard.py::test_class_prior_never_explodes` |
| TRAP-44 | 分布外警戒转人工 | 显式边界验证与可定位回执 | `src/scanproof/page_probes/service.py` | `tests/test_page_probes.py::test_ood_can_veto_a_high_point_forecast` |
| TRAP-53 | 逐笔与批量推断一致 | 显式边界验证与可定位回执 | `src/scanproof/missing_boost/service.py` | `tests/test_missing_boost.py::test_batch_and_singleton_agree` |
| TRAP-54 | 上游变化更新预览指纹 | 显式边界验证与可定位回执 | `src/scanproof/accession_log/service.py` | `tests/test_accession_log.py::test_changed_input_rejects_old_preview` |
| TRAP-61 | 已开扫卷在重派中保留原占位，风险下降也不撤 | 开扫锁定与占位序号守恒 | `src/scanproof/rescan_assignment/redispatch.py` | `tests/test_redispatch.py::test_started_volume_keeps_original_slot_even_when_area_deactivated` |
| TRAP-62 | 停用分区的未开扫卷无偿退出，不计主动换单 | 换单口径区分分区退出与主动改派 | `src/scanproof/rescan_assignment/redispatch.py` | `tests/test_redispatch.py::test_area_deactivation_exits_are_not_counted_as_swaps` |
| TRAP-63 | 换单上限内优先覆盖高漏页风险，超限 fail-closed | 贪心顶替只挤更低优先级留任卷 | `src/scanproof/rescan_assignment/redispatch.py` | `tests/test_redispatch.py::test_swap_budget_prefers_higher_risk_within_limit` |
| TRAP-64 | 上游实测更新或开扫状态变化使旧试算失效 | 试算指纹绑定数据、参数与开扫状态 | `src/scanproof/workflow.py` | `tests/test_redispatch_api.py::test_scan_status_change_invalidates_old_trial_and_keeps_previous_plan` |

## 对账与不变量规则

- 扫描台分钟 = 已预留量 + 剩余量。
- 预览绑定输入数据、建模结果和容量参数。签发凭当前版本比较并返回可回放快照。
- 重派试算绑定数据指纹、基版号、容量/停用分区/换单上限和开扫状态指纹；任一变化旧指纹立即失效。
- 已开扫卷保留原分钟与占位序号，停用其分区也不退出；分区停用只让未开扫卷退出并腾分钟。
- 主动换单数 ≤ 班长填写的换单上限；分区停用退出和开扫锁定不占换单名额。
- 重派签发失败（指纹失效、版本冲突、参数非法）时不写入回执，上一版安排保持不变。
- 原始交付数量等于接收笔数和隔离笔数之和。
