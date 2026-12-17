import os
import platform
import sys
import ctypes
import pxz

from shared.shared_utils import env

current_progress = 0
_initialized = False

# Settings come from environment variables (or a .env file, see .env.example).
# A product name / validation key is only needed for SDK versions before 2024.2.0.24 and special cases.
#   AT_LICENSE_SERVER_HOST  licence server host name or address (optional if a node-locked licence is installed)
#   AT_LICENSE_SERVER_PORT  licence server port (FlexLM default: 27000)
#   AT_LICENSE_SERVER_TYPE  flexlm (default) or unity
#   AT_PRODUCT_NAME / AT_VALIDATION_KEY  optional


def initPixyz():
    """Initialise the Asset Transformer SDK once per process and acquire a licence."""
    global _initialized
    if _initialized:
        return
    print("Initializing Asset Transformer SDK")
    product_name = env.get("AT_PRODUCT_NAME")
    validation_key = env.get("AT_VALIDATION_KEY")
    if validation_key is None:
        pxz.initialize()
    else:
        pxz.initialize(product_name, validation_key)
    print(f"Asset Transformer SDK {pxz.core.getVersion()}")

    if debuggerIsActive():
        # set log level to INFO so that we can see the logs in the console
        pxz.core.configureInterfaceLogger(True, True, True)
        pxz.core.addConsoleVerbose(pxz.core.Verbose.INFO)
    else:
        pxz.core.configureInterfaceLogger(False, False, False)
    getPixyzLicense()
    # request the tokens the samples need; optional tokens are skipped if the licence does not include them
    for token in pxz.core.listTokens():
        try:
            pxz.core.needToken(token)
        except Exception:
            pass
    if os.name == "nt":
        initializeDedicatedGraphics()

    pxz.core.addProgressChangedCallback(onProgressChangedCallback, 0)
    pxz.core.addOnSessionResetCallback(onSessionResetCallback, 0)
    _initialized = True


def initializeDedicatedGraphics():
    """force program to be executed on discrete GPU in case of a dual integrated/discrete architecture
    """
    try:
        if platform.architecture()[0] == "64bit":
            nvapi = ctypes.WinDLL("nvapi64.dll")
        else:
            nvapi = ctypes.WinDLL("nvapi.dll")

        nvapi.fake()  # Call the 'fake' entry point
    except Exception:
        pass  # Ignore any exceptions since the 'fake' entry point doesn't exist


def debuggerIsActive() -> bool:
    """Return true if the debugger is currently active"""
    return hasattr(sys, 'gettrace') and sys.gettrace() is not None


def getPixyzLicense():
    print("Getting Asset Transformer license")
    # if no local licence is found, try the floating licence server from the environment
    if pxz.core.checkLicense():
        return
    host = env.get("AT_LICENSE_SERVER_HOST")
    if host is None:
        print("No licence found and AT_LICENSE_SERVER_HOST is not set. See .env.example.")
        return
    port = int(env.get("AT_LICENSE_SERVER_PORT", "27000"))
    server_type = pxz.core.LicenseServerType.UNITY if env.get("AT_LICENSE_SERVER_TYPE", "flexlm").lower() == "unity" \
        else pxz.core.LicenseServerType.FLEXLM
    pxz.core.configureLicenseServer(host, port, server_type)


def onProgressChangedCallback(progress):
    global current_progress
    if progress != -1:
        if progress % 5 == 0:
            if progress != current_progress:
                print("Progress: {0}".format(progress))
                current_progress = progress


def onSessionResetCallback():
    print("Session reset")
