import argparse
import signal


def main():
    parser = argparse.ArgumentParser(description="Start the FRIDAY voice service")
    parser.add_argument("--headless", action="store_true", help="Run voice and Team Mode without a terminal UI")
    args = parser.parse_args()

    def stop(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    from voice.service import run_voice_service
    run_voice_service(headless=args.headless)


if __name__ == "__main__":
    main()
