from aiogram import Bot
from aiogram.types import InlineKeyboardMarkup, InputRichBlockUnion, InputRichMessage, Message


async def send_rich_blocks(
    bot: Bot,
    chat_id: int,
    content: str | list[InputRichBlockUnion],
    reply_markup: InlineKeyboardMarkup | None = None,
) -> Message:
    rich_message = (
        InputRichMessage(markdown=content)
        if isinstance(content, str)
        else InputRichMessage(blocks=content)
    )
    return await bot.send_rich_message(
        chat_id=chat_id,
        rich_message=rich_message,
        reply_markup=reply_markup,
    )
