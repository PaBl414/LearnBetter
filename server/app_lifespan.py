"""Start and stop the background workers for the library API."""

import asyncio
from contextlib import asynccontextmanager, suppress
import logging
import sqlite3


logger = logging.getLogger("server.app")


def library_lifespan(exams, goals, documents, studio, rooms, feed, *, private):
    async def close_expired_exams():
        while True:
            await asyncio.sleep(2)
            try:
                await asyncio.to_thread(exams.expire)
            except sqlite3.OperationalError:
                logger.exception("Could not check test deadlines")

    async def study_reminders():
        while True:
            try:
                await asyncio.to_thread(goals.notify)
            except sqlite3.OperationalError:
                logger.exception("Could not check study reminders")
            await asyncio.sleep(30)

    async def contrast_expiration():
        from server.contrast import expire_checks, retire_suggestions
        from server.image_recall import ImageRecall
        loop = asyncio.get_running_loop()
        next_retirement = 0
        while True:
            try:
                await asyncio.to_thread(expire_checks, exams.library)
                if loop.time() >= next_retirement:
                    await asyncio.to_thread(retire_suggestions, exams.library)
                    await asyncio.to_thread(ImageRecall(exams.library).clean)
                    next_retirement = loop.time() + 3600
            except sqlite3.OperationalError:
                logger.exception("Could not expire private study sessions")
            await asyncio.sleep(60)

    async def read_documents():
        while True:
            try:
                if await asyncio.to_thread(documents.work_once):
                    await asyncio.sleep(0)
                    continue
            except (OSError, sqlite3.Error):
                logger.exception("Could not run a document job")
                await asyncio.to_thread(documents.recover)
            await asyncio.sleep(0.75)

    async def work_studio():
        while True:
            try:
                if await asyncio.to_thread(studio.work_once):
                    await asyncio.sleep(0)
                    continue
            except sqlite3.Error:
                logger.exception("Could not run a studio job")
                await asyncio.to_thread(studio.recover)
            await asyncio.sleep(0.75)

    @asynccontextmanager
    async def lifespan(app):
        if private:
            loop = asyncio.get_running_loop()
            wakes = [asyncio.Event(), asyncio.Event()]

            def notified(_):
                with suppress(RuntimeError):
                    for wake in wakes:
                        loop.call_soon_threadsafe(wake.set)

            async def work(engine, wake):
                delay = .1
                while not engine.stopping:
                    wake.clear()
                    try:
                        result = await asyncio.to_thread(engine.work_once)
                        if result == "busy":
                            await asyncio.sleep(.5)
                            continue
                        if result:
                            continue
                        delay = .1
                    except Exception:
                        logger.exception("Could not run a private job")
                        await asyncio.to_thread(engine.recover)
                        delay = min(delay * 2, 10)
                        await asyncio.sleep(delay)
                        continue
                    if not engine.stopping:
                        await wake.wait()

            await asyncio.to_thread(documents.recover)
            await asyncio.to_thread(studio.recover)
            with feed.signal.listen(notified):
                workers = [asyncio.create_task(work(engine, wake)) for engine, wake in zip((documents, studio), wakes)]
                expiration = asyncio.create_task(contrast_expiration())
                try:
                    yield
                finally:
                    expiration.cancel()
                    with suppress(asyncio.CancelledError):
                        await expiration
                    documents.stopping = studio.stopping = True
                    for wake in wakes:
                        wake.set()
                    await asyncio.gather(*workers)
            return
        await asyncio.to_thread(exams.expire)
        await asyncio.to_thread(documents.recover)
        studio.stopping = False
        await asyncio.to_thread(studio.recover)
        await asyncio.to_thread(rooms.recover)
        tasks = [asyncio.create_task(close_expired_exams()), asyncio.create_task(study_reminders())]
        tasks += [asyncio.create_task(read_documents()), asyncio.create_task(work_studio())]
        try:
            yield
        finally:
            studio.stopping = True
            for task in tasks:
                task.cancel()
            for task in tasks:
                with suppress(asyncio.CancelledError):
                    await task

    return lifespan
