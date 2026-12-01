#!/usr/bin/env bash
set -euo pipefail

TREE_DIR="device/xiaomi/chenfeng"

if [[ ! -d "${TREE_DIR}/.git" ]]; then
    echo "Error: '${TREE_DIR}' not found. Run this script from the ROM source root." >&2
    exit 1
fi

PATCH_CONTENT=$(cat <<'EOF'
diff --git a/lineage_chenfeng.mk b/lineage_chenfeng.mk
index deeea3a..0bc3ecf 100644
--- a/lineage_chenfeng.mk
+++ b/lineage_chenfeng.mk
@@ -12,6 +12,19 @@ $(call inherit-product, $(SRC_TARGET_DIR)/product/full_base_telephony.mk)
 override TARGET_INCLUDE_VIPERFX := false
 $(call inherit-product, vendor/lineage/config/common_full_phone.mk)
 
+# AxionOS
+TARGET_DISABLE_EPPE := true
+# Camera information (multiple sensors supported)
+AXION_CAMERA_REAR_INFO := 50,50,12
+AXION_CAMERA_FRONT_INFO := 32,32
+
+# Maintainer name (underscores become spaces in the UI)
+AXION_MAINTAINER := Groot
+
+# Processor name (underscores become spaces)
+AXION_PROCESSOR := Snapdragon_8s_Gen_3
+WITH_GMS := true
+
 # Inherit from chenfeng device
 $(call inherit-product, device/xiaomi/chenfeng/device.mk)
 
EOF
)

if git -C "${TREE_DIR}" apply --check --reverse <<<"${PATCH_CONTENT}" 2>/dev/null; then
    echo "Changes are already applied to ${TREE_DIR}."
    exit 0
fi

git -C "${TREE_DIR}" apply <<<"${PATCH_CONTENT}"
echo "Successfully applied AxionOS chenfeng changes to ${TREE_DIR}."
git -C "${TREE_DIR}" status --short
