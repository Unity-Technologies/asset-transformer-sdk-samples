"""Fill in pipeline.template.json and write pipeline.json, ready to create in Pipeline Automation.

It puts upa_optimise.py into the Execute custom script step's `script` field
(the field holds the script's source as one JSON string) and replaces the
<..._ACTION_ID> and <CONFIGURATION_ID> placeholders.

Action IDs depend on the deployment and the app versions available in your
organisation. The defaults below were the Available versions on Unity's public
cloud when this sample was written: look yours up (see README.md) and pass them
as arguments if they differ.

  python build_pipeline.py
  python build_pipeline.py --custom-script-action <id> --output my_pipeline.json
"""
import argparse
import json
import os

here = os.path.dirname(os.path.abspath(__file__))

DEFAULTS = {
    "get_asset": "ad7cbc97-36d5-46ac-99fc-89ea88025b26-1.1.2-Get-asset",
    "create_asset": "ad7cbc97-36d5-46ac-99fc-89ea88025b26-1.1.2-Create-asset",
    "add_file": "ad7cbc97-36d5-46ac-99fc-89ea88025b26-1.1.2-Add-file",
    "custom_script": "9dadfc21-2cd6-4dff-a31e-7a64967579c9-1.3.1-Execute-custom-script---Requires-Unity-Industry",
    # Linux, 1 vCPU, 4 GiB. Pick a larger configuration for big assemblies.
    "configuration": "21a311c6-da72-488a-9688-374824e1c751",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--get-asset-action", default=DEFAULTS["get_asset"])
    parser.add_argument("--create-asset-action", default=DEFAULTS["create_asset"])
    parser.add_argument("--add-file-action", default=DEFAULTS["add_file"])
    parser.add_argument("--custom-script-action", default=DEFAULTS["custom_script"])
    parser.add_argument("--configuration", default=DEFAULTS["configuration"])
    parser.add_argument("--script", default=os.path.join(here, "upa_optimise.py"))
    parser.add_argument("--output", default=os.path.join(here, "_output", "pipeline.json"))
    args = parser.parse_args()

    with open(os.path.join(here, "pipeline.template.json"), encoding="utf-8") as f:
        pipeline = json.load(f)
    with open(args.script, encoding="utf-8") as f:
        script = f.read()

    action_ids = {
        "<GET_ASSET_ACTION_ID>": args.get_asset_action,
        "<CREATE_ASSET_ACTION_ID>": args.create_asset_action,
        "<ADD_FILE_ACTION_ID>": args.add_file_action,
        "<EXECUTE_CUSTOM_SCRIPT_ACTION_ID>": args.custom_script_action,
    }
    for step in pipeline["steps"]:
        action = step["action"]
        action["actionId"] = action_ids[action["actionId"]]
        action["configurationId"] = args.configuration
        if "script" in action["inputParameters"]:
            action["inputParameters"]["script"] = script

    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(pipeline, f, indent=2)
    print(f"Wrote {args.output} ({len(script)} characters of script)")


if __name__ == "__main__":
    main()
