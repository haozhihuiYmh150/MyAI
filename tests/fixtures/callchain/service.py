from config import read_settings


def load_project(name):
    settings = read_settings(name)
    return settings["mode"]
