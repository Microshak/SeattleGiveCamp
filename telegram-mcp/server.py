#!/usr/bin/env python3
"""
Telegram MCP Server — exposes a send_message tool for sending Telegram messages
via the Model Context Protocol.

Usage:
    python server.py

Configuration:
    Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env or environment.
"""

import asyncio
import os
import logging
from pathlib import Path

from dotenv import load_dotenv
from mcp.server import Server
from mcp.types import Tool, TextContent
from telegram import Bot

# Load .env from same directory as this script
_env_path = Path(__file__).resolve().parent / ".env"
load_dotenv(_env_path)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("telegram-mcp")

# ── Configuration ────────────────────────────────────────────────────────
BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

# ── MCP Server ───────────────────────────────────────────────────────────
server = Server("telegram-mcp")


@server.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="send_message",
            description="Send a text message to the configured Telegram chat. Can also send Markdown or HTML formatted messages.",
            inputSchema={
                "type": "object",
                "properties": {
                    "text": {
                        "type": "string",
                        "description": "The message text to send",
                    },
                    "parse_mode": {
                        "type": "string",
                        "enum": ["None", "Markdown", "MarkdownV2", "HTML"],
                        "description": "Parse mode for formatting. Defaults to None (plain text).",
                        "default": "None",
                    },
                },
                "required": ["text"],
            },
        )
    ]


@server.call_tool()
async def call_tool(name: str, arguments: dict) -> list[TextContent]:
    if name == "send_message":
        return await _send_message(arguments)
    else:
        raise ValueError(f"Unknown tool: {name}")


async def _send_message(args: dict) -> list[TextContent]:
    text = args.get("text", "")
    parse_mode_raw = args.get("parse_mode", "None")

    if not BOT_TOKEN:
        return [TextContent(
            type="text",
            text="Error: TELEGRAM_BOT_TOKEN not set. Copy .env.example to .env and add your bot token from @BotFather."
        )]
    if not CHAT_ID:
        return [TextContent(
            type="text",
            text="Error: TELEGRAM_CHAT_ID not set. Copy .env.example to .env and add your chat ID. See GETTING_STARTED.md for instructions."
        )]

    parse_mode = None if parse_mode_raw == "None" else parse_mode_raw

    try:
        bot = Bot(token=BOT_TOKEN)
        msg = await bot.send_message(
            chat_id=CHAT_ID,
            text=text,
            parse_mode=parse_mode,
        )
        logger.info(f"Message sent (id={msg.message_id})")
        return [TextContent(
            type="text",
            text=f"✓ Message sent! (message_id={msg.message_id})"
        )]
    except Exception as e:
        logger.error(f"Failed to send message: {e}")
        return [TextContent(
            type="text",
            text=f"Error sending message: {e}"
        )]


async def main():
    """Entry point for stdio-based MCP transport."""
    from mcp.server.stdio import stdio_server

    logger.info("Starting Telegram MCP server...")
    if not BOT_TOKEN:
        logger.warning("TELEGRAM_BOT_TOKEN not set — send_message will fail until configured.")
    if not CHAT_ID:
        logger.warning("TELEGRAM_CHAT_ID not set — send_message will fail until configured.")

    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
