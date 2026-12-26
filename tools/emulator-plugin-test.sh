#!/usr/bin/env bash
# Verify every OMREA plugin terminal command on a real Android emulator.
#
# The same way OpenManager runs them: tools/simulate_command.py substitutes the
# placeholders like OmPackageSecurity.buildSafeCommand does, and the result is
# executed in the device shell with OpenManager's own tools (om-box applets and
# its apktool, taken from the installed APK) on PATH.
#
# Runs inside reactivecircus/android-emulator-runner (adb available, boot done
# is NOT guaranteed yet: we wait for it).
set -u

WORK=/data/local/tmp/omtest
FAILURES=0

mkdir -p screenshots
rm -f screenshots/*.png

ok()  { echo "  ok: $1"; }
fail() { echo "  FAIL: $1"; FAILURES=$((FAILURES + 1)); }
step() { echo; echo "=== $1 ==="; }

# run_cmd <label> <manifest> <action> <path> [settings...]
# Simulates, pushes and executes one plugin action with the working directory
# OpenManager would give it ({dir}); echoes its output.
run_cmd() {
    local manifest="$1" action="$2" path="$3"
    shift 3
    local cmdfile cwd
    cwd=$(python3 tools/simulate_command.py "$manifest" "$action" --path "$path" --print-cwd)
    cmdfile=$(mktemp)
    python3 tools/simulate_command.py "$manifest" "$action" --path "$path" --settings "$@" > "$cmdfile"
    adb push "$cmdfile" "$WORK/cmd.sh" > /dev/null
    adb shell "export PATH=$WORK/om-box:\$PATH; cd $cwd; sh $WORK/cmd.sh"
    rm -f "$cmdfile"
}

# dev_cmd <shell command line>  (runs with the OMREA tools on PATH)
dev_cmd() {
    adb shell "export PATH=$WORK/om-box:\$PATH; cd $WORK; $1"
}

echo ">>> Waiting for the emulator to finish booting..."
adb wait-for-device
while [ "$(adb shell getprop sys.boot_completed | tr -d '\r')" != "1" ]; do
    sleep 3
done
echo ">>> Emulator booted: $(adb shell getprop ro.product.model | tr -d '\r') / Android $(adb shell getprop ro.build.version.release | tr -d '\r')"
echo ">>> Device ABIs: $(adb shell getprop ro.product.cpu.abilist | tr -d '\r')"

step "Prepare OpenManager's apktool on the device"
OM_APK=$(ls apk-to-test/*.apk 2>/dev/null | head -n 1)
if [ -z "$OM_APK" ]; then
    echo "ERROR: no OpenManager APK in apk-to-test/"
    exit 1
fi
# The release APK ships ARM ABIs only and an x86_64 image may refuse it
# (INSTALL_FAILED_NO_MATCHING_ABIS). The install is best effort: apktool runs
# from the pushed APK either way, so the plugins are tested even when the app
# itself cannot be installed on this image.
OM_INSTALLED=""
OUT=$(adb install -r -d -t "$OM_APK" 2>&1) && OM_INSTALLED=1 || true
if [ -n "$OM_INSTALLED" ]; then
    echo "  OpenManager installed: its terminal tools and UI are available"
    adb shell pm grant com.y.om android.permission.READ_EXTERNAL_STORAGE 2>/dev/null || true
    adb shell pm grant com.y.om android.permission.WRITE_EXTERNAL_STORAGE 2>/dev/null || true
else
    echo "  note: OpenManager does not install on this image:"
    echo "$OUT" | head -n 3
    echo "        its apktool will run from the APK pushed below instead"
fi
adb push "$OM_APK" /data/local/tmp/om.apk > /dev/null

step "Put OpenManager's terminal tools on the device"
adb shell "mkdir -p $WORK/om-box" > /dev/null
rm -rf ombox
mkdir -p ombox
USED_ABI=""
for ABI in arm64-v8a x86_64 armeabi-v7a; do
    if unzip -o -j "$OM_APK" "lib/$ABI/libom_box.so" -d ombox/ > /dev/null 2>&1; then
        USED_ABI=$ABI
        break
    fi
done
if [ -z "$USED_ABI" ]; then
    echo "ERROR: libom_box.so is not in the APK"
    exit 1
fi
echo "  using om-box for $USED_ABI"
adb push ombox/libom_box.so "$WORK/om-box/libom_box.so" > /dev/null
# Link the applets only when the library can actually execute on this device
# (ARM libs on an x86_64 image need ARM translation; without it the device's
# own toybox tools cover grep/find/head/tr for the tests).
if adb shell "$WORK/om-box/cat /dev/null" > /dev/null 2>&1; then
    echo "  om-box executes here: linking its applets into PATH"
    adb shell "cd $WORK/om-box && for n in grep egrep fgrep find cat head tail tar xxd sha256sum base64 stat ls; do ln -sf libom_box.so $n; done" > /dev/null
else
    echo "  note: om-box libs cannot execute here; the device's own tools will be used"
fi
{
    echo '#!/system/bin/sh'
    echo 'export CLASSPATH=/data/local/tmp/om.apk'
    echo 'exec /system/bin/app_process /system/bin me.zhanghai.android.files.filelist.ApktoolCli "$@"'
} > ombox/apktool
adb push ombox/apktool "$WORK/om-box/apktool" > /dev/null
adb shell "chmod 755 $WORK/om-box/apktool" > /dev/null

step "Create the test fixtures"
rm -rf fixtures
mkdir -p fixtures/proj/smali/com/test/pairip fixtures/nsdir
cat > fixtures/proj/apktool.yml <<'EOF'
version: 2.11.1
EOF
cat > fixtures/proj/AndroidManifest.xml <<'EOF'
<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="com.test.pairip" android:versionCode="1" android:versionName="1.0">
    <application android:label="Pairip Test App">
        <activity android:name=".MainActivity" android:exported="true">
            <intent-filter>
                <action android:name="android.intent.action.MAIN" />
                <category android:name="android.intent.category.LAUNCHER" />
            </intent-filter>
        </activity>
    </application>
</manifest>
EOF
cat > fixtures/proj/smali/com/test/pairip/PairipCheck.smali <<'EOF'
.class public Lcom/test/pairip/PairipCheck;
.super Ljava/lang/Object;

.method public isTrusted()Z
    .locals 2
    const-string v0, "pairip core trusted"
    const/4 v1, 0x1
    return v1
.end method
EOF
cat > fixtures/rootcheck.smali <<'EOF'
.class public Lcom/example/RootCheck;
.super Ljava/lang/Object;

.method public isRooted()Z
    .locals 2
    const-string v0, "/system/bin/su"
    const-string v1, "test-keys"
    const-string v0, "com.topjohnwu.magisk"
    const-string v1, "foo value"
    return v1
.end method
EOF
cat > fixtures/pins.xml <<'EOF'
<?xml version="1.0" encoding="utf-8"?>
<network-security-config>
    <base-config cleartextTrafficPermitted="true">
        <trust-anchors>
            <certificates src="system" />
            <certificates src="user" />
        </trust-anchors>
    </base-config>
    <domain-config>
        <domain includeSubdomains="true">example.com</domain>
        <pin-set expiration="2030-01-01">
            <pin digest="SHA-256">AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=</pin>
            <pin digest="SHA-256">BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB=</pin>
        </pin-set>
    </domain-config>
</network-security-config>
EOF
cat > fixtures/pin.smali <<'EOF'
.class public Lcom/example/PinnedClient;
.super Ljava/lang/Object;

.method public builder()Lokhttp3/CertificatePinner$Builder;
    .locals 1
    new-instance v0, Lokhttp3/CertificatePinner$Builder;
    invoke-direct {v0}, Lokhttp3/CertificatePinner$Builder;<init> ()V
    return-object v0
.end method
EOF
printf 'https://example.com/secret\0\0\0HELLOWORLD123\0tail' > fixtures/binfile.bin
cat > fixtures/hello.sh <<'EOF'
#!/system/bin/sh
echo hello-from-omrea
EOF
adb push fixtures "$WORK/fix" > /dev/null
adb shell "mkdir -p $WORK/fix/nsdir" > /dev/null
echo "  fix/ contains: $(adb shell ls "$WORK/fix" | tr -d '\r' | tr '\n' ' ')"

step "Build the fixture APK with the built-in apktool"
OUT=$(dev_cmd "apktool b fix/proj -o fix/test.apk && echo APKBUILT")
echo "$OUT"
if echo "$OUT" | grep -q APKBUILT; then
    ok "apktool built fixtures/test.apk"
else
    fail "apktool could not build the fixture APK"
fi

step "bypass-pairip: Scan PairIP"
OUT=$(run_cmd plugins/bypass-pairip/manifest.json pairip_scan "$WORK/fix/test.apk")
echo "$OUT"
if echo "$OUT" | grep -qi pairip; then ok "scan finds the pairip markers"; else fail "scan did not find pairip markers"; fi

step "bypass-pairip: Bypass PairIP"
OUT=$(run_cmd plugins/bypass-pairip/manifest.json pairip_bypass "$WORK/fix/test.apk" remove_libs=true patch_smali=true write_report=true)
echo "$OUT"
if echo "$OUT" | grep -q "patched:"; then ok "smali and manifest were patched"; else fail "no patched files reported"; fi
OUT=$(dev_cmd "apktool d -f -o fix/check fix/test-pairip-bypass.apk && grep -rh bypassed fix/check/smali fix/check/AndroidManifest.xml | head -n 3")
echo "$OUT"
if echo "$OUT" | grep -q bypassed; then ok "the rebuilt APK contains the bypassed strings"; else fail "rebuilt APK lacks the bypassed strings"; fi
if dev_cmd "[ -f fix/test-pairip-report.txt ]"; then ok "the report file was written"; else fail "report file missing"; fi

step "bypass-root-detect: Scan Root Detection"
OUT=$(run_cmd plugins/bypass-root-detect/manifest.json root_scan "$WORK/fix/rootcheck.smali")
echo "$OUT"
if echo "$OUT" | grep -q "system/bin/su"; then ok "scan lists the su markers"; else fail "scan did not list the su markers"; fi

step "bypass-root-detect: Patch Root Detection"
OUT=$(run_cmd plugins/bypass-root-detect/manifest.json root_patch "$WORK/fix/rootcheck.smali" backup=true extra_pairs=foo=bar)
echo "$OUT"
OUT=$(dev_cmd "cat fix/rootcheck.smali")
echo "$OUT"
echo "$OUT" | grep -q "system/bin/sh" && ok "su paths replaced" || fail "su paths not replaced"
echo "$OUT" | grep -q "release-keys" && ok "test-keys replaced" || fail "test-keys not replaced"
echo "$OUT" | grep -q "magiskbypass" && ok "magisk replaced" || fail "magisk not replaced"
echo "$OUT" | grep -q "bar value" && ok "custom from=to pair applied" || fail "custom pair not applied"
if dev_cmd "[ -f fix/rootcheck.smali.orig ]"; then ok "backup .orig kept"; else fail "backup .orig missing"; fi

step "bypass-ssl-pinning: Generate NSC"
OUT=$(run_cmd plugins/bypass-ssl-pinning/manifest.json nsc_generate "$WORK/fix/nsdir")
echo "$OUT"
if dev_cmd "[ -f fix/nsdir/network_security_config.xml ]"; then ok "network_security_config.xml written"; else fail "network_security_config.xml missing"; fi
if dev_cmd "grep -c trust-anchors fix/nsdir/network_security_config.xml" | grep -qv '^0$'; then ok "trust-anchors present"; else fail "trust-anchors missing"; fi

step "bypass-ssl-pinning: Strip Pins (XML)"
OUT=$(run_cmd plugins/bypass-ssl-pinning/manifest.json nsc_strip_pins "$WORK/fix/pins.xml")
echo "$OUT"
OUT=$(dev_cmd "cat fix/pins.xml")
echo "$OUT"
echo "$OUT" | grep -q "<pin" && fail "pins still present" || ok "pins removed"
echo "$OUT" | grep -q "trust-anchors" && ok "trust-anchors kept" || fail "trust-anchors lost"

step "bypass-ssl-pinning: Patch Smali Pins"
OUT=$(run_cmd plugins/bypass-ssl-pinning/manifest.json smali_pin_bypass "$WORK/fix/pin.smali")
echo "$OUT"
OUT=$(dev_cmd "cat fix/pin.smali")
echo "$OUT" | grep -q "CertificatePinnerBypass" && ok "pinning markers patched" || fail "pinning markers not patched"

step "apk-strings: Extract Strings"
OUT=$(run_cmd plugins/apk-strings/manifest.json extract_strings "$WORK/fix/binfile.bin" min_len=6)
echo "$OUT"
OUT=$(dev_cmd "cat fix/binfile.strings.txt")
echo "$OUT"
echo "$OUT" | grep -q "HELLOWORLD123" && ok "strings extracted from a binary" || fail "strings not extracted"
echo "$OUT" | grep -q "example.com/secret" && ok "URLs found" || fail "URLs not found"

step "run-shell: Run Shell Script"
OUT=$(run_cmd plugins/run-shell/manifest.json run_sh "$WORK/fix/hello.sh" interpreter=auto verbose=false)
echo "$OUT"
echo "$OUT" | grep -q "hello-from-omrea" && ok "the script ran and printed" || fail "the script did not print"
echo "$OUT" | grep -q "Exit code: 0" && ok "exit code reported" || fail "exit code not reported"

step "app-id-editor: Show App IDs"
OUT=$(run_cmd plugins/app-id-editor/manifest.json show_ids "$WORK/fix")
echo "$OUT"
echo "$OUT" | grep -q "android_id:" && ok "identifiers shown" || fail "identifiers not shown"

step "app-id-editor: Set APK Package ID"
OUT=$(run_cmd plugins/app-id-editor/manifest.json set_apk_package "$WORK/fix/test.apk" new_package=com.anhot11.test)
echo "$OUT"
if echo "$OUT" | grep -q "com.test.pairip -> com.anhot11.test"; then ok "package id changed"; else fail "package id not changed"; fi
OUT=$(dev_cmd "apktool d -f -o fix/checkid fix/test-newid.apk && grep -o 'package=\"[^\"]*\"' fix/checkid/AndroidManifest.xml | head -n 1")
echo "$OUT"
echo "$OUT" | grep -q 'com.anhot11.test' && ok "rebuilt APK carries the new id" || fail "rebuilt APK lacks the new id"

step "app-id-editor: Randomize App IDs"
OUT=$(run_cmd plugins/app-id-editor/manifest.json randomize_ids "$WORK/fix" random_serial=false)
echo "$OUT"
echo "$OUT" | grep -Eq "android_id ->|could not write" && ok "android_id handled" || fail "android_id not handled"

step "text-tools"
echo "  ok: copy_transformed actions have no terminal command; build_registry.py validates them"

step "Screenshots and crash check"
if [ -n "$OM_INSTALLED" ]; then
    adb shell am start -W -S -n com.y.om/me.zhanghai.android.files.filelist.FileListActivity > /dev/null
    sleep 4
    adb shell screencap -p /data/local/tmp/01_om_file_list.png > /dev/null
    adb pull /data/local/tmp/01_om_file_list.png screenshots/01_om_file_list.png > /dev/null || true
    adb shell am start -W -S -n com.y.om/me.zhanghai.android.files.terminal.TerminalActivity > /dev/null
    sleep 3
    adb shell screencap -p /data/local/tmp/02_om_terminal.png > /dev/null
    adb pull /data/local/tmp/02_om_terminal.png screenshots/02_om_terminal.png > /dev/null || true
else
    adb shell screencap -p /data/local/tmp/01_emulator_home.png > /dev/null
    adb pull /data/local/tmp/01_emulator_home.png screenshots/01_emulator_home.png > /dev/null || true
fi
adb logcat -d > emulator-logcat.log
CRASHES=$(grep -A 5 "FATAL EXCEPTION" emulator-logcat.log | grep "com.y.om" || true)
if [ -z "$CRASHES" ]; then
    ok "no fatal crash in logcat"
else
    fail "fatal crash in logcat"
    echo "$CRASHES"
fi

echo
echo "=========================================================="
if [ "$FAILURES" -eq 0 ]; then
    echo "   ALL PLUGIN CHECKS PASSED ON THE EMULATOR"
else
    echo "   $FAILURES CHECK(S) FAILED"
fi
echo "=========================================================="
ls -la screenshots/ || true
exit "$FAILURES"
