# 第五组 · 樊天源（26241215280）· DeepTutor 课程作业

| 作业信息 | 内容 |
| --- | --- |
| 姓名 | 樊天源 |
| 学号 | 26241215280 |
| 小组 | 第五组 |
| 小组课题 | 多智能体系统安全 |
| GitHub 账号 | fty020702 |
| 项目编号 | 03 · DeepTutor |
| 个人作业分支 | `students/26241215280/project-03` |
| 本次整理日期 | 2026-10-22 |

## 本次交付

围绕 Colosseum 论文分享后的学习问题，完成 DeepTutor 运行验证、六组连续问答、概念纠错、指标算例和评测方案整理；补充本机部署的访问范围限制。

- [课程报告与个人工作范围](课程报告.md)
- [学习对话摘录](学习对话摘录.md)
- [运行与验证说明](运行与验证.md)
- [身份与验证摘要](submission.json)
- [PR 提交文案](PR说明.md)

代码修改位于 `../../deeptutor/runtime/launcher.py`，将生产启动流程中的前端 HOSTNAME 与后端监听地址统一为 127.0.0.1。DeepTutor 原有架构、模型后端和许可证保留。

## 课程要求与证据

| [项目 03 要求](../../COURSE.md) | 本次可核对的材料 |
| --- | --- |
| 环境、运行命令与最小示例 | [运行与验证](运行与验证.md#版本与入口)给出上游版本、启动方式和端口。[提交摘要](submission.json)记录 HTTP 检查、实际问答及笔记归档结果。 |
| 一项明确的修改与前后行为 | [运行与验证](运行与验证.md#代码修改)给出课程基线、个人分支及独立部署的监听配置对照。 |
| 复现步骤与局限 | [运行与验证](运行与验证.md#验证内容)给出运行检查和源码复核方法。[课程报告](课程报告.md#本次个人工作范围)说明个人工作及仍待验证的知识库检索。 |

## 个人材料与小组材料的对应

本目录按本人学号组织，作为第五组课题下的项目 03 个人工作记录；不能代表第五组其他成员的全部工作。2026-10-26 用户指定的课程协作入口为 <https://github.com/RoseLYi/xidian-ai-security-class-project-new>，GitHub 已确认该仓库 Fork 自教师课程仓库。整合后的资料入口为 <https://github.com/RoseLYi/xidian-ai-security-class-project-new/tree/main/projects/multi-agent-security-research>；原独立资料仓库作为导入来源保留。个人 Colosseum PPT 不包含在本次提交中。

## 提交识别方式

PR 标题使用 `[03] 26241215280 - 樊天源`，正文注明第五组和本次完成范围。当前本地 `origin` 指向小组协作 Fork `RoseLYi/xidian-ai-security-class-project-new`。按[教师仓库的提交流程](../../../../README.md#协作方式fork--个人分支--推送--pr)，应在确认个人 Fork 后推送个人分支，并向 `CDJDAA/xidian-ai-security-class-project-new:main` 提交草稿 PR。2026-11-27 核对时，本作业已在本地留痕，教师仓库尚无对应 PR。

## 验证范围

已完成对话与笔记归档验证；Colosseum 复现、攻击防御评测和知识库检索列入后续工作。本目录不包含登录凭据、完整运行目录、私人配置或模型权重。
