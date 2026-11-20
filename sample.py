def greet(name: str) -> str:
    if not name.strip():
        return "Hello, world!"
    return f"Hello, {name}!"


if __name__ == "__main__":
    print(greet("Remote Desktop"))
