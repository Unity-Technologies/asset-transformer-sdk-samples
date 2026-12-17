import json
import os
import sys
import time

# make the samples root (python/Windows) importable however this script is started
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ctypes import windll

from ImportOptimiseExport import import_optimise_export as import_optimise_export
from shared.shared_utils.pixyz_utils import pixyz_init as pixyz_init


def main(config_file):
    printLogo()
    input_folder, output_folder, extensions, optimization, publish_to_assetmanager, orgid, projid, collection_path, tags = readConfig(
        config_file)

    waiting = False

    while 1:
        input_files = [file for file in os.listdir(input_folder)
                       if (os.path.isfile(input_folder + '/' + file) and getFileExtension(file) not in ['.xml', ''])]

        if len(input_files) == 0:
            if not waiting:
                print('\n')
                print('Waiting for files to process...\n')
                waiting = True
            time.sleep(1)
            continue
        elif not isCopyFinished(input_folder + '/' + input_files[0]):
            time.sleep(1)
            continue
        else:
            waiting = False

        input_file = input_folder + '/' + input_files[0]
        executePixyzSDK(input_file, output_folder, extensions, optimization, publish_to_assetmanager, orgid, projid,
                        collection_path, tags)

        os.remove(input_file)  # remove when finishing processing


def readConfig(config_file):
    with open(config_file) as config:
        inputs = json.load(config)

    # Get arguments from config json file
    # relative folders are resolved from the config file's folder
    config_dir = os.path.dirname(os.path.abspath(config_file))
    input_folder = os.path.join(config_dir, inputs['input_folder'])
    output_folder = os.path.join(config_dir, inputs['output_folder'])
    extensions = inputs['extensions']
    optimization = asBool(inputs['optimization'])
    # read asset manager cloud inputs
    publish_to_assetmanager = asBool(inputs['publish_to_assetmanager'])
    orgid = inputs['orgid']
    projid = inputs['projid']
    collection_path = inputs['collectionpath']
    tags = inputs['tags']

    print('\n')
    print('Input folder: %s\n' % input_folder)
    print('Output folder: %s\n' % output_folder)
    print('Extensions: %s\n' % ' '.join(extensions))
    print('Publish to Asset Manager: %s\n' % publish_to_assetmanager)
    print('Organisation ID: %s\n' % orgid)
    print('Project ID: %s\n' % projid)
    print('Collection Path: %s\n' % collection_path)
    print('Asset Tags: %s\n' % tags)

    return input_folder, output_folder, extensions, optimization, publish_to_assetmanager, orgid, projid, collection_path, tags


def asBool(value):
    """Accept JSON booleans and the older "True"/"False" strings."""
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes")
    return bool(value)


def isCopyFinished(inputFile):
    """
    Check if the file that was dropped in the input folder has finished being copied
    """
    generic_write = 1 << 30
    file_share_read = 0x00000001
    open_existing = 3
    file_attribute_normal = 0x80
    handle = windll.Kernel32.CreateFileW(inputFile, generic_write, file_share_read, None, open_existing,
                                         file_attribute_normal, None)
    if handle != -1:
        windll.Kernel32.CloseHandle(handle)
        return True
    return False


def getFileExtension(file):
    return os.path.splitext(file)[1]


def executePixyzSDK(input_file, output_folder, extensions, optimization, publish_to_assetmanager, orgid, projid,
                    collection_path, tags):
    pixyz_init.initPixyz()
    # If you want to publish to Asset Manager make sure to change the config publish_to_assetmanager to True and
    # install the unity cloud SDK. Instructions are in the readme for setting up a service account
    if publish_to_assetmanager:
        from shared.shared_utils.unity_cloud_utils import unitycloud_init as unitycloud_init
        unitycloud_init.unitycloud_init()
    import_optimise_export.convertFile(input_file, output_folder, extensions, optimization, publish_to_assetmanager,
                                       orgid, projid, collection_path, tags)


def printLogo():
    print('')
    print("     #######                %######     ")
    print("  ##############        &#############& ")
    print("######      ######    ######      &#####")
    print("####          &###########          ####")
    print("####%            ######             ####")
    print(" #####&       &###### ####        #####%")
    print("   ######   ######    ######   &######  ")
    print("     ######& ###        &##########     ")
    print("       #######             ######       ")
    print("    &###########&       #### &######    ")
    print("  ######     ######  &######    ######& ")
    print(" #####         ##% ######         &####%")
    print("####%           %#######            ####")
    print("####%         ############&         ####")
    print(" #####&    %#####%     ######%    #####%")
    print("   ############          #############  ")
    print("     #######                %######     ")


if __name__ == "__main__":
    main(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"))
