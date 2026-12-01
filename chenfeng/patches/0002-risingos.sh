#!/usr/bin/env bash
set -euo pipefail

TREE_DIR="device/xiaomi/chenfeng"

if [[ ! -d "${TREE_DIR}/.git" ]]; then
    echo "Error: '${TREE_DIR}' not found. Run this script from the ROM source root." >&2
    exit 1
fi

PATCH_CONTENT=$(cat <<'EOF'
diff --git a/lineage_chenfeng.mk b/lineage_chenfeng.mk
index deeea3a..f6b709c 100644
--- a/lineage_chenfeng.mk
+++ b/lineage_chenfeng.mk
@@ -7,6 +7,19 @@
 $(call inherit-product, $(SRC_TARGET_DIR)/product/core_64_bit_only.mk)
 $(call inherit-product, $(SRC_TARGET_DIR)/product/full_base_telephony.mk)
 
+PRODUCT_BUILD_PROP_OVERRIDES += \
+    RisingChipset="Snapdragon 8s Gen 3" \
+    RisingMaintainer="Groot"
+
+RISING_MAINTAINER := Groot
+
+# Disable/enable blur support, false by default
+TARGET_ENABLE_BLUR := true
+
+# CORE build flags
+WITH_GMS := true
+TARGET_USES_PICO_GAPPS := true
+
 # Inherit some common Lineage stuff.
 override TARGET_INCLUDE_VIPERFX := false
 $(call inherit-product, vendor/lineage/config/common_full_phone.mk)
EOF
)

if git -C "${TREE_DIR}" apply --check --reverse <<<"${PATCH_CONTENT}" 2>/dev/null; then
    echo "Changes are already applied to ${TREE_DIR}."
    exit 0
fi

git -C "${TREE_DIR}" apply <<<"${PATCH_CONTENT}"
echo "Successfully applied RisingOS chenfeng changes to ${TREE_DIR}."
git -C "${TREE_DIR}" status --short
