# Learn building LunarisAOSP

## A. Initialize ROM source, use the `repo init` command from the official ROMs manifest.

1. Go to [https://github.com/Lunaris-AOSP/android](https://github.com/Lunaris-AOSP/android) and copy paste init or initialize command.

For faster downloads. Add `--depth 1` at last of the init command.

---
**Example:** 
If the original command is: `repo init -u https://github.com/Lunaris-AOSP/android -b 16.2 --git-lfs`

Then it would become: `repo init -u https://github.com/Lunaris-AOSP/android -b 16.2 --git-lfs --depth 1`

2.After adding the shallow cloning (--depth 1) tag, run the command.

## B. Sync/Download the rom source.

The way to do this fast: `repo sync -c --no-clone-bundle --no-tags --optimized-fetch --prune --force-sync -j$(nproc --all)`

Also, if you have made a lot of deletions or changes in the rom source, you can use the same command to reset the rom source (but it wont delete device trees, that has to be done manually)

## C. Downloading all the device trees.

You don't have to manually download all the device trees, just download the main one and it will auto download all the other required ones.

**ROM Branches: 17 / seventeen / lineage-24.0**
```bash
git clone https://gitlab.com/xiaomi-chenfeng/android_device_xiaomi_chenfeng.git -b lineage-24.0 device/xiaomi/chenfeng
```

**ROM Branches: 16.2 / sixteen-qpr2 / lineage-23.2**
```bash
git clone https://gitlab.com/xiaomi-chenfeng/android_device_xiaomi_chenfeng.git -b lineage-23.2 device/xiaomi/chenfeng
```
Don't fetch 16 branch rom source, use 16.2 or 17 wherever possible.

Now to download the rest of trees, simply run: `source build/envsetup.sh`

## D. Adding Lunaris data.
```bash
curl -fsSL https://raw.githubusercontent.com/marcmyworld/aosp-build-tools/refs/heads/main/chenfeng/patches/0001-lunaris.sh | bash
```

## E. Now continue building as per the manifest.