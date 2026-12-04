import asyncio
import sys
from logging import getLogger

from timetabler.bootstrap.application import run_application


def main() -> None:
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    try:
        asyncio.run(run_application())
    except KeyboardInterrupt:
        getLogger('main').critical('End of work...')


if __name__ == '__main__':
    main()
