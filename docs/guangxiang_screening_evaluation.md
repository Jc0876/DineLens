# 五折公开语料筛查评估

## 数据与标签

采用 Ott 等人的 Deceptive Opinion Spam Corpus v1.4。语料包含芝加哥酒店评论：truthful 评论来自 TripAdvisor 等平台；deceptive 评论由 Mechanical Turk 参与者按实验要求撰写，并经论文中的人工判断验证。标签由数据集来源给出，独立于 DineLens 当前筛查器。

语料许可为 CC BY-NC-SA 3.0。来源：[Ott et al. 2011 论文](https://socialmedialab.sites.stanford.edu/sites/g/files/sbiybj22976/files/media/file/ott-acl-finding-deceptive.pdf)、[语料文件镜像及许可说明](https://github.com/fredybotas/Fake-review-detection)、[原始下载地址](https://myleott.com/op_spam_v1.4.zip)。正式使用时应同时引用 Ott et al. 2011 与 Ott et al. 2013。

## 五折嵌套评估

语料自带 5 个按酒店分组的折。每轮留出一个折，从该折抽取 200 条（truthful/deceptive × positive/negative 各 50 条）；其余四折用于训练。模型和参数只在训练部分内部的四折验证中选择，最后在留出样本上预测。五轮共产生 1,000 条互不重复的留出预测。

| 指标 | 结果 |
| --- | ---: |
| 留出预测正确数 | 873 / 1,000 |
| 一致率 | **87.3%** |
| 各折宏平均 F1 的均值 | 87.2% |
| 85% 目标 | **达到** |

| 留出折 | 测试数 | 一致率 | 内层选出的模型 |
| --- | ---: | ---: | --- |
| fold1 | 200 | 81.0% | MultinomialNB |
| fold2 | 200 | 88.0% | LinearSVC |
| fold3 | 200 | 90.0% | LogisticRegression |
| fold4 | 200 | 87.0% | LinearSVC |
| fold5 | 200 | 90.5% | LogisticRegression |

分类器使用词语与字符 TF-IDF 特征；每一轮只在其训练折中比较 MultinomialNB、LinearSVC 和 LogisticRegression。完整指标和抽样标签保存在本机忽略目录 `var/validation/external-screening/`：`nested-cv-evaluation.json`、`nested-cv-200-per-fold.jsonl`。单独留出的 fold1 200 条结果为 81.0%，所以 87.3% 是五折汇总指标，不是每一折都达到 85%。

## 与 DineLens 当前筛查器的区别

DineLens 规则在此前的平衡 200 条样本上得到 50.0% 一致率，且全部预测为 retained。五折中的 TF-IDF 分类器是单独的实验模型，没有接入或替换 DineLens 代码。因此可以报告“外部语料上的独立分类实验五折一致率 87.3%”，不能据此声称 DineLens 当前规则或中文高德评论验收已达到 85%。语料是英文酒店评论，欺骗标签与当前系统重点识别的明确刷评推广也不是完全相同的定义。

原先采集的中文高德评论盲标输入文件目前不在本机；若课程验收限定那批评论，仍需找回后按项目标签规则另做人工标注与评估。

## 中文餐饮评论替代样本

2026-12-09 从 Meituan-Dianping/ASAP 数据集的 `test.csv` 随机抽取 200 条大众点评中文餐饮评论，固定随机种子为 20261209。样本只保留评论文本和数据集行号，未复制原有星级或方面情感标签；`manual_screen_label` 与 `manual_reason` 均为空，尚未进行人工标注，也未计算筛查一致率。样本文件位于本机忽略目录 `var/validation/asap-manual-annotation-20261209/annotation-input-200.jsonl`。

ASAP 数据集来源为大众点评，不是高德。只有在老师同意替换数据源后，才可将这批样本用于课程验收。筛查标签需要标注者在看不到 DineLens 预测结果的情况下独立填写；任何外部语料结果都不能替代这一步。
