import unity_cloud

from shared.shared_utils import env

# Service account credentials come from environment variables (or a .env file, see .env.example):
#   UNITY_SERVICE_ACCOUNT_KEY_ID
#   UNITY_SERVICE_ACCOUNT_SECRET_KEY


def unitycloud_init():
    print("Initializing Unity Cloud service account")
    key_id = env.get("UNITY_SERVICE_ACCOUNT_KEY_ID")
    secret_key = env.get("UNITY_SERVICE_ACCOUNT_SECRET_KEY")
    if key_id is None or secret_key is None:
        raise RuntimeError("Set UNITY_SERVICE_ACCOUNT_KEY_ID and UNITY_SERVICE_ACCOUNT_SECRET_KEY (see .env.example)")
    unity_cloud.initialize()
    unity_cloud.identity.service_account.use(key_id, secret_key)
