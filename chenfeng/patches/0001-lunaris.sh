#!/usr/bin/env bash
set -euo pipefail

TREE_DIR="device/xiaomi/chenfeng"

if [[ ! -d "${TREE_DIR}/.git" ]]; then
    echo "Error: '${TREE_DIR}' not found. Run this script from the ROM source root." >&2
    exit 1
fi

PATCH_CONTENT=$(cat <<'EOF'
diff --git a/lineage_chenfeng.mk b/lineage_chenfeng.mk
index deeea3a..4be4620 100644
--- a/lineage_chenfeng.mk
+++ b/lineage_chenfeng.mk
@@ -10,6 +10,10 @@ $(call inherit-product, $(SRC_TARGET_DIR)/product/full_base_telephony.mk)
 
 # Inherit some common Lineage stuff.
 override TARGET_INCLUDE_VIPERFX := false
+TARGET_CUSTOM_UDFPS := true
+WITH_GMS := true
+WITH_GMS_COMMS_SUITE := false
+TARGET_USE_MAPS := true
 $(call inherit-product, vendor/lineage/config/common_full_phone.mk)
 
 # Inherit from chenfeng device
diff --git a/overlay/SettingsOverlayChenfeng/res/values/lunaris_strings.xml b/overlay/SettingsOverlayChenfeng/res/values/lunaris_strings.xml
new file mode 100644
index 0000000..373fe6b
--- /dev/null
+++ b/overlay/SettingsOverlayChenfeng/res/values/lunaris_strings.xml
@@ -0,0 +1,23 @@
+<?xml version="1.0" encoding="utf-8"?>
+<!--
+     Copyright (C) 2018 The LineageOS Project
+
+     Licensed under the Apache License, Version 2.0 (the "License");
+     you may not use this file except in compliance with the License.
+     You may obtain a copy of the License at
+
+          http://www.apache.org/licenses/LICENSE-2.0
+
+     Unless required by applicable law or agreed to in writing, software
+     distributed under the License is distributed on an "AS IS" BASIS,
+     WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
+     See the License for the specific language governing permissions and
+     limitations under the License.
+-->
+
+<resources xmlns:xliff="urn:oasis:names:tc:xliff:document:1.2">
+    <string name="lunaris_device_message">Xiaomi 14 Civi</string>
+    <string name="lunaris_processor_code_message">Snapdragon® 8s Gen 3</string>
+    <string name="lunaris_battery_type_message">4700 mAh</string>
+    <string name="lunaris_screen_message">6.55 1.5K 120Hz Amoled</string>
+</resources>
diff --git a/props/product.prop b/props/product.prop
index 91583cf..9419d0d 100644
--- a/props/product.prop
+++ b/props/product.prop
@@ -10,3 +10,6 @@ media.stagefright.audio.deep=true
 # Gaming
 # base_system.mk ships ro.surface_flinger.game_default_frame_rate_override=60
 debug.graphics.game_default_frame_rate.disabled=true
+
+# Maintainer
+ro.lunaris.maintainer=Groot
EOF
)

if git -C "${TREE_DIR}" apply --check --reverse <<<"${PATCH_CONTENT}" 2>/dev/null; then
    echo "Changes are already applied to ${TREE_DIR}."
    exit 0
fi

git -C "${TREE_DIR}" apply <<<"${PATCH_CONTENT}"
echo "Successfully applied Lunaris chenfeng changes to ${TREE_DIR}."
git -C "${TREE_DIR}" status --short
