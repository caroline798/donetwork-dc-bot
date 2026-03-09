# DONetwork Discord Bot

这是一个为 DONetwork 社区设计的 Discord 智能回复机器人，具备以下功能：

- **智能问答**：基于提供的知识库回答用户问题，并保持专业、风趣的风格。
- **自动语言切换**：根据用户消息语言（中/英）自动切换回复语言。
- **置信度判断**：低置信度回复将通知管理员。
- **每日数据统计报告**：每天定时生成社区活跃度、人数变化、讨论话题和低置信度问题报告，并私信发送给管理员。
- **实时内容审核**：自动检测 FUD、垃圾广告和人身攻击，并根据违规次数进行阶梯式惩罚（删除消息、禁言）。

## 部署说明

### 环境变量
部署前，请确保设置以下环境变量：

- `DISCORD_BOT_TOKEN`: Discord 机器人的 Bot Token。
- `ADMIN_DISCORD_ID`: 管理员的 Discord 用户 ID，用于接收低置信度问题和每日报告。
- `OPENAI_API_KEY`: OpenAI API Key，用于 AI 问答、话题总结和内容审核。

### 权限要求
- 机器人需要拥有 `Manage Messages`（管理消息）和 `Moderate Members`（超时/禁言成员）的权限。
- 在 Discord Developer Portal 的 Bot 页面中，需要开启 **Privileged Gateway Intents** 中的 `MESSAGE CONTENT INTENT`、`PRESENCE INTENT` 和 `SERVER MEMBERS INTENT`。

### 启动命令
`worker: python donetwork_discord_bot.py`
