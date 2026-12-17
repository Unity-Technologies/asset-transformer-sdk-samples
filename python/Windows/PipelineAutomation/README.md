# Pipeline Automation: run an Asset Transformer script in the cloud

**Experimental learning sample.**

This sample runs an Asset Transformer script in Unity Pipeline Automation instead of on your machine. The pipeline takes a CAD asset from Asset Manager, tessellates and decimates it, and publishes the GLB as a new asset that references the source.

```
Get asset  ->  Execute custom script (upa_optimise.py)  ->  Create asset  ->  Add file
```

You don't need a local licence to run the pipeline: the script step runs in a container that has the SDK and a licence. It needs an organisation with Unity Industry.

| File | What it is |
| --- | --- |
| `upa_optimise.py` | The script that runs in the Execute custom script step. Inputs come only from its command line. |
| `run_local.py` | Runs the same script on your machine, with your licence, so you can test it before uploading it. |
| `pipeline.template.json` | The pipeline definition with placeholders for action IDs and the script. |
| `build_pipeline.py` | Fills in the template and writes `_output/pipeline.json`. |

## How the script differs from a local script

- **No SDK start-up or licence code.** The container has already called `pxz.initialize()` and taken a licence. `run_local.py` does that part for you locally.
- **Inputs come from argparse only.** The step's `parameters` field is the script's command line. Template expressions such as `{{inputParameters.ratio}}` are resolved in `parameters` but not in `script`, which is saved as a file as it is.
- **Fixed folders.** Get asset downloads to `/workspace/input`. Add file uploads everything in `/workspace/output`, so the script writes the GLB and a small `.report.json` there.
- **No Asset Manager calls.** The script has no Asset Manager credentials. Publishing is done by the Create asset and Add file steps after it. Create asset gets the source asset in `sourceProjectId`, `sourceAssetId` and `sourceAssetVersionId`, with `referenceType: "Converted"`, so the new asset shows where it came from.

When given a folder, the script imports the largest assembly file, because a CAD folder's top assembly is usually the biggest. Pass `--file <name>` to choose another file.

## 1. Test the script locally

```
python run_local.py                                    # SkidLoader sample, --quality medium --ratio 0.5
python run_local.py --input-dir D:/models/pump --quality low --ratio 0.3
```

The output goes to `_output/`. On the SkidLoader, `--quality medium` gives 333 parts and about 904,000 triangles. `--ratio 0.5` brings that down to about 452,000.

## 2. Look up the action IDs in your organisation

Action IDs look like `<app id>-<app version>-<action name>`, for example `ad7cbc97-...-1.1.2-Get-asset`. They depend on the deployment and on which app versions are *Available* in your organisation. `build_pipeline.py` has the public-cloud IDs from when this sample was written as defaults. To check them, use the Pipeline Automation REST API (base URL `https://automation.services.api.unity.com/v1`, [API reference](https://services.docs.unity.com/automation/v1/)):

1. List the apps and find *Asset Manager* (for Get asset, Create asset and Add file) and *Asset Transformer* (for Execute custom script).
2. List each app's versions and keep one whose lifecycle status is `Available`. A pipeline that uses a Draft app version cannot be made Available.
3. Read that version's actions. Each has its exact `actionId` and its input parameters.

You also need a `configurationId` for the machine the steps run on. The default is a Linux machine with 1 vCPU and 4 GiB. Use a bigger one for large assemblies.

## 3. Build the pipeline definition

```
python build_pipeline.py
python build_pipeline.py --custom-script-action <id> --configuration <id>
```

This writes `_output/pipeline.json`, with `upa_optimise.py` as the `script` string. Keep the script in this repository and rebuild the definition when you change it: a script edited inside JSON is hard to review.

## 4. Create, publish and run the pipeline

With a token for a user or service account that has the *Automation Developer* role in the organisation:

1. `POST /organizations/{orgId}/pipelines` with `pipeline.json` as the body. This creates the pipeline at version 1.0.0 as a Draft.
2. `POST /organizations/{orgId}/pipelines/{pipelineId}/versions/1.0.0/status/Available` publishes that version. Only Draft versions can be edited, so to change the script later, create a new version (for example 1.0.1).
3. `POST /organizations/{orgId}/pipelines/{pipelineId}/versions/1.0.0/trigger` runs it, with the inputs in the body:

```json
{ "inputs": { "projectId": "...", "assetId": "...", "assetVersionId": "...", "quality": "medium", "ratio": "0.5" } }
```

You can also run it from the Pipeline Automation page in the Unity Cloud dashboard. The pickers in the definition let you choose the project, asset and version there.

Each step's log shows what the script printed, including its arguments and the final report. If the step fails, check these things in this order:

1. The arguments it received.
2. Whether the files are where it looked: the log lists what it found under `/workspace/input`.
3. The SDK call that raised the error.

## If you get stuck: use an agent

The [Industry AI Workflows](https://github.com/Unity-Technologies/industry-ai-workflows) Claude Code plugins do these steps from a conversation:

- **`upa-mcp`** (Pipeline Automation) looks up action IDs in your organisation, validates a definition without creating it, creates and publishes pipelines, triggers jobs and reads step logs. Its `pipeline-authoring` skill holds the JSON rules that cause HTTP 400s when they are broken.
- **`uat-mcp`** (Asset Transformer) has the `at-upa-scripting` skill for writing the script body. It can also run a `pxz` script locally so you can try it before you upload it.

Doing it by hand once, as above, helps you see what the agent does for you.
