import asyncio

from timetabler.bootstrap.application import run_application


def main() -> None:
    try:
        asyncio.run(run_application())
    except KeyboardInterrupt:
        raise SystemExit(130) from None


if __name__ == '__main__':
    main()
