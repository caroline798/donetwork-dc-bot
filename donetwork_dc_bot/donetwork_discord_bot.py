
import logging
import os
import openai
import discord
from discord.ext import commands, tasks
from langdetect import detect, DetectorFactory
import datetime
import pytz
from collections import defaultdict

# 确保每次检测结果一致
DetectorFactory.seed = 0

# --- 配置区域 ---
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# Discord Bot Token
DISCORD_BOT_TOKEN = os.getenv("DISCORD_BOT_TOKEN")

# 管理员 Discord 用户 ID
ADMIN_DISCORD_ID = int(os.getenv("ADMIN_DISCORD_ID"))

# OpenAI API 配置
openai.api_key = os.getenv("OPENAI_API_KEY")
OPENAI_MODEL = "gpt-4.1-mini"

# --- 数据存储 ---
KNOWLEDGE_BASE_PATH = "/home/ubuntu/donetwork_knowledge.txt"
knowledge_base = ""
if os.path.exists(KNOWLEDGE_BASE_PATH):
    with open(KNOWLEDGE_BASE_PATH, "r", encoding="utf-8") as f:
        knowledge_base = f.read()
else:
    logger.error(f"知识库文件不存在: {KNOWLEDGE_BASE_PATH}")

# 内存数据存储
daily_stats = {
    "active_users": set(),
    "messages": [],
    "low_confidence_issues": [],
    "guild_ids": set()
}
previous_day_member_counts = {}
violation_counts = defaultdict(int) # 存储用户违规次数

# --- AI 核心功能 ---

async def check_violation(message_text: str) -> str | None:
    """使用 OpenAI API 检测消息是否违规"""
    system_prompt = (
        "你是一个内容审核员。请判断以下消息是否包含 FUD（恐惧、不确定、怀疑）、垃圾广告或人身攻击。\n"
        "- FUD: 唱空项目、散布恐慌、无端质疑项目可信度。\n"
        "- SPAM: 推广其他项目、发送无关链接、刷屏。\n"
        "- ATTACK: 骂人、侮辱、威胁他人。\n"
        "如果消息违规，请只返回 'FUD', 'SPAM', 'ATTACK' 中的一个。如果内容正常，请只返回 'NONE'。"
    )
    try:
        response = openai.chat.completions.create(
            model=OPENAI_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": message_text}
            ],
            temperature=0,
            max_tokens=10
        )
        result = response.choices[0].message.content.strip().upper()
        if result in ['FUD', 'SPAM', 'ATTACK']:
            return result
        return None
    except Exception as e:
        logger.error(f"AI 内容审核失败: {e}")
        return None

async def get_ai_response(prompt: str, lang: str) -> (str, float):
    system_message_cn = f"你是一个名为 DONetwork Bot 的智能回复机器人，你的任务是在 Discord 频道中回复用户消息。你需要根据提供的 DONetwork 项目知识库来回答问题，并保持专业不失风趣，活泼但保证项目方的专业形象。如果问题超出知识库范围，或者你认为回答的置信度低于85%，请明确表示你无法直接回答，并建议联系管理员。\n\nDONetwork 项目知识库：\n{knowledge_base}"
    system_message_en = f"You are an intelligent response bot named DONetwork Bot, and your task is to reply to user messages in Discord channels. You need to answer questions based on the provided DONetwork project knowledge base, maintaining a professional yet humorous style, lively but ensuring the professional image of the project party. If the question is outside the scope of the knowledge base, or if you believe the confidence of the answer is below 85%, please clearly state that you cannot answer directly and suggest contacting an administrator.\n\nDONetwork Project Knowledge Base:\n{knowledge_base}"

    system_message = system_message_cn if lang == 'zh-cn' else system_message_en

    messages = [
        {"role": "system", "content": system_message},
        {"role": "user", "content": prompt}
    ]
    
    try:
        response = openai.chat.completions.create(
            model=OPENAI_MODEL,
            messages=messages,
            temperature=0.7,
            max_tokens=500,
        )
        
        ai_text = response.choices[0].message.content.strip()
        
        confidence = 0.90
        if any(word in ai_text.lower() for word in ["无法回答", "请联系管理员", "cannot answer", "contact an administrator"]):
            confidence = 0.70
        elif len(ai_text) < 30:
            confidence = 0.80
        
        return ai_text, confidence
        
    except Exception as e:
        logger.error(f"OpenAI API 调用失败: {e}")
        return "抱歉，AI 服务暂时无法响应。" if lang == 'zh-cn' else "Sorry, AI service is unavailable.", 0.5

async def summarize_topics(messages: list[str], lang: str) -> str:
    if not messages:
        return "无主要讨论话题。" if lang == 'zh-cn' else "No main discussion topics."
    
    messages_str = '\n'.join(messages)

    if lang == 'zh-cn':
        prompt = f"""请总结以下群组消息中的3-5个主要讨论话题。请用简洁的语言列出。

消息内容：
{messages_str}"""
    else: # lang == 'en'
        prompt = f"""Please summarize 3-5 main discussion topics from the following group messages. List them concisely.

Messages:
{messages_str}"""

    messages_for_summary = [
        {"role": "system", "content": "你是一个善于总结讨论话题的AI助手。" if lang == 'zh-cn' else "You are an AI assistant skilled at summarizing discussion topics."}, 
        {"role": "user", "content": prompt}
    ]

    try:
        response = openai.chat.completions.create(
            model=OPENAI_MODEL,
            messages=messages_for_summary,
            temperature=0.5,
            max_tokens=200,
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        logger.error(f"AI 总结话题失败: {e}")
        return "无法总结主要讨论话题。" if lang == 'zh-cn' else "Unable to summarize main discussion topics."

# --- Discord 机器人设置 ---
intents = discord.Intents.default()
intents.message_content = True
intents.members = True
intents.guilds = True # 需要获取服务器成员信息

bot = commands.Bot(command_prefix='!', intents=intents)

@bot.event
async def on_ready():
    logger.info(f'Discord 机器人已登录为 {bot.user} (ID: {bot.user.id})')
    logger.info(f'已加入的服务器: {[guild.name for guild in bot.guilds]}')
    for guild in bot.guilds:
        daily_stats["guild_ids"].add(guild.id)
        previous_day_member_counts[guild.id] = guild.member_count # 初始化成员数量
    daily_report_task.start() # 启动每日报告任务

@bot.event
async def on_message(message):
    # 记录收到的每一条消息用于调试
    logger.info(f"收到消息: '{message.content}' 来自 {message.author} (ID: {message.author.id}) 在频道 {message.channel} (ID: {message.channel.id})")

    # 不回复机器人自己的消息
    if message.author == bot.user:
        return

    # 忽略私聊
    if isinstance(message.channel, discord.DMChannel):
        return

    user_message = message.content
    if not user_message:
        logger.warning("收到空消息内容，请检查是否开启了 MESSAGE CONTENT INTENT")
        return

    # 1. 内容审核
    violation_type = await check_violation(user_message)
    if violation_type:
        await handle_violation(message, violation_type, user_message)
        return # 违规消息不进行后续处理

    # 2. 收集统计数据
    daily_stats["active_users"].add(message.author.id)
    daily_stats["messages"].append(user_message)
    if message.guild: # 确保在服务器中
        daily_stats["guild_ids"].add(message.guild.id)

    # 3. 智能问答
    lang = 'en'
    try:
        if any('\u4e00' <= char <= '\u9fff' for char in user_message):
            lang = 'zh-cn'
        else:
            detected_lang = detect(user_message)
            if detected_lang == 'zh-cn':
                lang = 'zh-cn'
    except Exception as e:
        logger.warning(f"语言检测异常: {e}，默认使用英文")
        lang = 'en'

    async with message.channel.typing():
        ai_response, confidence = await get_ai_response(user_message, lang)

        if confidence < 0.85:
            response_text = "感谢你的问题，我们的管理员会尽快为你解答！" if lang == 'zh-cn' else "Thank you for your question. Our administrators will answer you as soon as possible!"
            await message.channel.send(response_text)
            
            issue_info = {
                "username": str(message.author),
                "user_id": message.author.id,
                "channel": str(message.channel),
                "message": user_message,
                "confidence": confidence
            }
            daily_stats["low_confidence_issues"].append(issue_info)

            if ADMIN_DISCORD_ID:
                try:
                    admin_user = await bot.fetch_user(ADMIN_DISCORD_ID)
                    admin_msg = f"低置信度问题提醒：\n用户: {issue_info['username']} ({issue_info['user_id']})\n频道: {issue_info['channel']}\n内容: {issue_info['message']}\nAI 置信度: {issue_info['confidence']:.2f}"
                    await admin_user.send(admin_msg)
                    logger.info(f"已私聊通知管理员 {ADMIN_DISCORD_ID} 关于低置信度问题。")
                except Exception as e:
                    logger.error(f"私聊通知管理员失败: {e}")
        else:
            await message.channel.send(ai_response)
            logger.info(f"已回复消息，置信度: {confidence}")

    await bot.process_commands(message)

async def handle_violation(message: discord.Message, violation_type: str, message_text: str):
    """处理违规消息，执行删除、禁言和上报"""
    # 重要提示：机器人需要有 'Manage Messages' 和 'Moderate Members' 权限
    user = message.author
    guild = message.guild
    user_id = user.id
    username = str(user)

    try:
        await message.delete()
        logger.info(f"已删除用户 {username} ({user_id}) 的违规消息: {message_text}")
    except discord.Forbidden:
        logger.error(f"删除消息失败 (权限不足，请授予 Manage Messages 权限): {message_text}")
        # 如果删除失败，仍然尝试进行后续惩罚和上报
    except Exception as e:
        logger.error(f"删除消息失败: {e}")

    violation_counts[user_id] += 1
    count = violation_counts[user_id]
    action_taken = "删除消息并警告"
    mute_duration_text = ""
    mute_seconds = 0

    try:
        if count == 1:
            await message.channel.send(f"{user.mention} 您的消息因涉及[{violation_type}]已被删除，请注意言论，共同维护社区环境。")
        elif count == 2:
            mute_seconds = 10 * 60 # 10分钟
            action_taken = "删除消息并禁言10分钟"
            mute_duration_text = " (10分钟)"
        elif count == 3:
            mute_seconds = 24 * 60 * 60 # 1天
            action_taken = "删除消息并禁言1天"
            mute_duration_text = " (1天)"
        else:
            days = count - 2
            mute_seconds = days * 24 * 60 * 60
            action_taken = f"删除消息并禁言{days}天"
            mute_duration_text = f" ({days}天)"
        
        if mute_seconds > 0 and guild:
            # Discord 的 timeout 权限需要 Moderate Members
            await guild.timeout(user, datetime.timedelta(seconds=mute_seconds), reason=f"违规 {violation_type} 第 {count} 次")
            logger.info(f"已禁言用户 {username} ({user_id}) {mute_duration_text}")

    except discord.Forbidden:
        logger.error(f"执行禁言失败 (权限不足，请授予 Moderate Members 权限): {username}")
        action_taken = "删除消息 (禁言失败，权限不足)"
    except Exception as e:
        logger.error(f"执行惩罚失败: {e}")
        action_taken = "删除消息 (惩罚失败)"

    # 上报管理员
    report_text = (f"== 内容审核通知 ==\n"
                   f"用户: {username} ({user_id})\n"
                   f"违规次数: 第 {count} 次\n"
                   f"违规类型: {violation_type}\n"
                   f"违规内容: {message_text}\n"
                   f"处理结果: {action_taken}{mute_duration_text}")
    if ADMIN_DISCORD_ID:
        try:
            admin_user = await bot.fetch_user(ADMIN_DISCORD_ID)
            await admin_user.send(report_text)
            logger.info(f"已上报管理员 {ADMIN_DISCORD_ID} 违规事件。")
        except Exception as e:
            logger.error(f"上报管理员失败: {e}")

# --- 每日报告生成与发送函数 ---
@tasks.loop(time=datetime.time(hour=20, minute=0, tzinfo=pytz.timezone('Asia/Shanghai')))
async def daily_report_task():
    global daily_stats, previous_day_member_counts

    logger.info("开始生成每日统计报告...")

    # 1. 当天活跃人数
    active_users_count = len(daily_stats["active_users"])

    # 2. 社区总人数变化
    current_member_counts = {}
    total_current_members = 0
    for guild_id in daily_stats["guild_ids"]:
        try:
            guild = bot.get_guild(guild_id)
            if guild:
                await guild.chunk()
                count = guild.member_count
                current_member_counts[guild.id] = count
                total_current_members += count
            else:
                logger.warning(f"无法找到 Guild ID: {guild_id}")
        except Exception as e:
            logger.warning(f"无法获取服务器 {guild_id} 的成员数量: {e}")

    total_previous_members = sum(previous_day_member_counts.values())
    member_change = total_current_members - total_previous_members
    member_change_text = f"总人数变化: {member_change} (昨日总人数: {total_previous_members}, 今日总人数: {total_current_members})"

    # 3. 主要讨论话题
    main_topics = await summarize_topics(daily_stats["messages"], 'zh-cn') # 默认中文报告

    # 4. 用户遇到的问题
    low_confidence_issues_text = "\n".join([
        f"- 用户: {issue['username']} ({issue['user_id']}), 频道: {issue['channel']}\n  问题: {issue['message']}\n  AI 置信度: {issue['confidence']:.2f}"
        for issue in daily_stats["low_confidence_issues"]
    ])
    if not low_confidence_issues_text:
        low_confidence_issues_text = "无。"

    report_text = f"""
每日社区统计报告 ({datetime.date.today().strftime("%Y-%m-%d")})

活跃人数: {active_users_count}
{member_change_text}

主要讨论话题:
{main_topics}

需要管理员介入的问题:
{low_confidence_issues_text}
"""

    if ADMIN_DISCORD_ID:
        try:
            admin_user = await bot.fetch_user(ADMIN_DISCORD_ID)
            await admin_user.send(report_text)
            logger.info(f"每日统计报告已发送给管理员 {ADMIN_DISCORD_ID}")
        except Exception as e:
            logger.error(f"发送每日统计报告给管理员 {ADMIN_DISCORD_ID} 失败: {e}")
    else:
        logger.warning("未配置管理员 Discord ID，无法发送每日报告。")

    # 重置每日统计数据并更新昨日成员数量
    previous_day_member_counts = current_member_counts
    daily_stats = {
        "active_users": set(),
        "messages": [],
        "low_confidence_issues": [],
        "guild_ids": daily_stats["guild_ids"].copy() # 保留服务器ID
    }
    logger.info("每日统计报告生成并发送完成，数据已重置。")

if __name__ == '__main__':
    bot.run(DISCORD_BOT_TOKEN)
