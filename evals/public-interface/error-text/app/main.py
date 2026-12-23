from app.settings import load


def main():
    """Say where the app would listen."""
    settings = load("settings.json")
    print(f"{settings['host']}:{settings['port']}")
