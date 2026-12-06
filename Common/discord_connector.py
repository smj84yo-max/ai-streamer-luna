import asyncio
import os
import queue
import threading


class DiscordConnector:
    def __init__(self, input_queue: "queue.Queue", token: str | None = None, allowed_channel_ids: list[int] | None = None):
        self.input_queue = input_queue
        self.token = token or os.getenv("DISCORD_BOT_TOKEN", "")
        self.allowed_channel_ids = allowed_channel_ids or self._parse_allowed_channel_ids(os.getenv("DISCORD_ALLOWED_CHANNEL_IDS", ""))

        self._loop = None
        self._client = None
        self._discord = None
        self._voice = None
        self._thread = None

    def _parse_allowed_channel_ids(self, raw: str) -> list[int]:
        ids = []
        for part in (raw or "").replace(";", ",").split(","):
            part = (part or "").strip()
            if not part:
                continue
            try:
                ids.append(int(part))
            except Exception:
                pass
        return ids

    def run(self):
        try:
            import discord
        except Exception as e:
            self.input_queue.put(("System", f"Discord 라이브러리 로드 실패: {e}", "Discord"))
            return
        self._discord = discord

        if not self.token:
            self.input_queue.put(("System", "DISCORD_BOT_TOKEN이 설정되지 않았습니다.", "Discord"))
            return

        intents = discord.Intents.default()
        intents.message_content = True
        intents.guilds = True
        intents.messages = True
        intents.dm_messages = True

        client = discord.Client(intents=intents)
        self._client = client

        @client.event
        async def on_ready():
            self.input_queue.put(("System", f"Discord 로그인 성공: {client.user}", "Discord"))

        @client.event
        async def on_message(message):
            try:
                if message.author.bot:
                    return

                if self.allowed_channel_ids:
                    if getattr(message.channel, "id", None) not in self.allowed_channel_ids:
                        return

                content = (message.content or "").strip()
                if not content:
                    return

                sender = getattr(message.author, "display_name", None) or getattr(message.author, "name", None) or "User"
                channel_id = getattr(message.channel, "id", 0) or 0
                message_id = getattr(message, "id", 0) or 0

                self.input_queue.put(("Discord", content, sender, int(channel_id), int(message_id)))
            except Exception as e:
                self.input_queue.put(("System", f"Discord on_message 오류: {e}", "Discord"))

        @client.event
        async def on_voice_state_update(member, before, after):
            try:
                if client.user and member.id == client.user.id:
                    if after and after.channel:
                        self.input_queue.put(("System", f"Discord 음성 채널 참가: {after.channel}", "Discord"))
                    elif before and before.channel and not (after and after.channel):
                        self.input_queue.put(("System", "Discord 음성 채널 퇴장", "Discord"))
            except Exception:
                pass

        loop = asyncio.new_event_loop()
        self._loop = loop
        try:
            asyncio.set_event_loop(loop)
            loop.run_until_complete(client.start(self.token))
        finally:
            try:
                loop.run_until_complete(client.close())
            except Exception:
                pass
            try:
                loop.close()
            except Exception:
                pass

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self.run, daemon=True)
        self._thread.start()

    def stop(self):
        try:
            if self._loop and self._client:
                fut = asyncio.run_coroutine_threadsafe(self._client.close(), self._loop)
                try:
                    fut.result(timeout=3)
                except Exception:
                    pass
        except Exception:
            pass

    def join_voice(self, guild_id: int, channel_id: int):
        if not self._loop or not self._client:
            self.input_queue.put(("System", "Discord 클라이언트가 아직 준비되지 않았습니다.", "Discord"))
            return

        async def worker():
            try:
                guild = self._client.get_guild(int(guild_id))
                if not guild:
                    guild = await self._client.fetch_guild(int(guild_id))
                channel = guild.get_channel(int(channel_id)) if guild else None
                if not channel:
                    channel = await self._client.fetch_channel(int(channel_id))

                if not channel:
                    self.input_queue.put(("System", "Discord 음성 채널을 찾지 못했습니다.", "Discord"))
                    return

                if self._voice and self._voice.is_connected():
                    try:
                        if self._voice.channel and getattr(self._voice.channel, "id", None) == int(channel_id):
                            return
                    except Exception:
                        pass
                    try:
                        await self._voice.move_to(channel)
                        return
                    except Exception:
                        pass

                self._voice = await channel.connect()
            except Exception as e:
                self.input_queue.put(("System", f"Discord 음성 참가 실패: {e}", "Discord"))

        asyncio.run_coroutine_threadsafe(worker(), self._loop)

    def leave_voice(self):
        if not self._loop or not self._client:
            return

        async def worker():
            try:
                if self._voice and self._voice.is_connected():
                    try:
                        self._voice.stop()
                    except Exception:
                        pass
                    await self._voice.disconnect(force=True)
            except Exception:
                pass
            finally:
                self._voice = None

        asyncio.run_coroutine_threadsafe(worker(), self._loop)

    def play_audio_file(self, file_path: str):
        if not file_path:
            return
        if not self._loop or not self._client or not self._discord:
            return

        def worker():
            try:
                if not self._voice or not self._voice.is_connected():
                    return
                if self._voice.is_playing():
                    self._voice.stop()
                source = self._discord.FFmpegPCMAudio(file_path)
                self._voice.play(source)
            except Exception as e:
                self.input_queue.put(("System", f"Discord 음성 재생 실패: {e}", "Discord"))

        try:
            self._loop.call_soon_threadsafe(worker)
        except Exception:
            pass

    def send_reply(self, channel_id: int, reply_text: str, reply_to_message_id: int | None = None):
        if not reply_text:
            return
        if not self._loop or not self._client:
            return

        async def worker():
            try:
                channel = self._client.get_channel(int(channel_id))
                if not channel:
                    try:
                        channel = await self._client.fetch_channel(int(channel_id))
                    except Exception:
                        return

                if reply_to_message_id:
                    try:
                        msg = await channel.fetch_message(int(reply_to_message_id))
                        await msg.reply(reply_text, mention_author=False)
                        return
                    except Exception:
                        pass

                await channel.send(reply_text)
            except Exception as e:
                self.input_queue.put(("System", f"Discord send_reply 오류: {e}", "Discord"))

        try:
            asyncio.run_coroutine_threadsafe(worker(), self._loop)
        except Exception:
            pass
