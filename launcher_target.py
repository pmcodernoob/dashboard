"""Identify the installed CleanYourTV Home component, including custom application IDs."""
import re


STOCK = "com.gathin.tvhome"
MAIN_CLASS = STOCK + ".MainActivity"
PACKAGE = re.compile(r"[a-zA-Z][\w]*(?:\.[a-zA-Z][\w]*)+", re.ASCII)
HOME_INTENT = ("-a", "android.intent.action.MAIN", "-c", "android.intent.category.HOME")


def _homes(output):
    for line in output.splitlines():
        package, sep, component = line.strip().partition("/")
        if sep and PACKAGE.fullmatch(package):
            if component.startswith("."):
                component = package + component
            if component == MAIN_CLASS:
                yield package


def find_launcher(adb):
    """Prefer the active Home, then the stock ID, then a single recognized alternate."""
    def query(*arguments):
        try:
            return adb("shell", *arguments)
        except (OSError, RuntimeError, ValueError):
            return ""

    current = next(_homes(query("cmd", "package", "resolve-activity", "--brief", *HOME_INTENT)), None)
    if current:
        return current
    homes = set(_homes(query("cmd", "package", "query-activities", "--components", *HOME_INTENT)))
    if STOCK in homes:
        return STOCK
    if len(homes) == 1:
        return next(iter(homes))
    if not homes and any(line.startswith("package:/") for line in query("pm", "path", STOCK).splitlines()):
        return STOCK
    return None
