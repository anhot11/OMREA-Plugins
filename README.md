# OMREA Plugins

Plugins (`.omplugin`) para [OpenManager](https://github.com/uamo11/OpenManager), centrados en **ingeniería inversa**: bypass de protecciones, análisis de APKs y utilidades para RE. Siguen el esquema oficial de plugins v1 (ver [SCHEMA.md](SCHEMA.md) y la [documentación de OpenManager-Plugins](https://github.com/uamo11/OpenManager-Plugins)).

**Autor:** [anhot11](https://github.com/anhot11) · **Licencia:** MIT · **Esquema:** OpenManager v1

[![Validate](https://img.shields.io/github/actions/workflow/status/anhot11/OMREA-Plugins/validate.yml?label=Validate)](https://github.com/anhot11/OMREA-Plugins/actions/workflows/validate.yml)
[![Emulator Verification](https://img.shields.io/github/actions/workflow/status/anhot11/OMREA-Plugins/emulator.yml?label=Emulator%20Verification)](https://github.com/anhot11/OMREA-Plugins/actions/workflows/emulator.yml)

## Instalar este repositorio en OpenManager

OpenManager trae por defecto el repositorio oficial (`uamo11/OpenManager-Plugins`). Para añadir este:

1. Abre **Herramientas → Extensiones y temas** en OpenManager.
2. Ve a la pestaña **Repos** y toca **Añadir repo de GitHub**.
3. Pega `anhot11/OMREA-Plugins` (o `https://github.com/anhot11/OMREA-Plugins`).
4. Explora, revisa los permisos que declara cada plugin e instálalo: cada paquete se verifica con **SHA-256**.

## Plugins incluidos

| Paquete | ID | Qué hace | Permisos |
| --- | --- | --- | --- |
| `dist/bypass-pairip-1.0.0.omplugin` | `com.anhot11.omrea.bypass-pairip` | Escanea y parchea la protección **PairIP** de Google (`libpairipcore.so`, la comprobación VM detrás del pantalla *"Get this app from Play"*). Escanea los marcadores del APK; el bypass lo decodifica con el `apktool` integrado de OpenManager, quita las librerías PairIP, neutraliza las cadenas `pairip` en el smali de PairIP/Integrity y en el manifiesto, y recompila un APK sin firmar para firmarlo con el firmador de OpenManager. | `file.read`, `terminal.exec` |
| `dist/bypass-root-detect-1.0.0.omplugin` | `com.anhot11.omrea.bypass-root-detect` | Parchea detección de **root** en un `.smali`: Scan informa qué marcadores contiene (rutas `su`, `test-keys`, Magisk, Xposed, superuser, rooted); el parche las reemplaza por valores inofensivos y acepta tus propios pares `de=para`. Copia `.orig` opcional. | `file.read`, `terminal.exec` |
| `dist/bypass-ssl-pinning-1.0.0.omplugin` | `com.anhot11.omrea.bypass-ssl-pinning` | Tres herramientas de **SSL pinning**: genera un `network_security_config.xml` listo (confía en CA del usuario, sin pins), quita los `<pin-set>` de un XML existente y neutraliza marcadores de pinning (`CertificatePinner`, `pin-sha256`, `Public-Key-Pins`) en smali. Requiere OpenManager 3.7.0+. | `file.read`, `terminal.exec` |
| `dist/apk-strings-1.0.0.omplugin` | `com.anhot11.omrea.apk-strings` | Extrae las **cadenas imprimibles** de un APK, DEX, JAR, `.so` o binario a `<nombre>.strings.txt` junto al archivo. Usa `strings` si existe (plugin Linux/TermEx) o `grep` integrado. Longitud mínima ajustable. | `file.read`, `terminal.exec` |
| `dist/text-tools-1.0.0.omplugin` | `com.anhot11.omrea.text-tools` | Cinco herramientas **sin conexión** en el menú de selección del editor: SHA-256, Base64 ida/vuelta, URL encode/decode del texto seleccionado. | `editor.selection`, `clipboard.write` |
| `dist/run-shell-1.0.0.omplugin` | `com.anhot11.omrea.run-shell` | Ejecuta un script **`.sh`** desde la lista de archivos en la terminal integrada (como el Python Runner con `.py`). Intérprete `auto`/`sh`/`bash`/`ksh`/`ash` y modo `-x`. | `terminal.exec`, `file.read` |
| `dist/app-id-editor-1.0.0.omplugin` | `com.anhot11.omrea.app-id-editor` | Edita **identificadores de apps**: *Show App IDs* imprime los que varían entre teléfonos (android_id, serial, modelo); *Root Recon* informa de su, SELinux, montaje de `/system` y verified boot cuando hay root; *Set APK Package ID* cambia el id de paquete de un APK con el apktool integrado y lo recompila sin firmar; *Randomize App IDs* escribe un `android_id` nuevo y, con root, también `ro.serialno` y `ro.product.model/brand` (a la manera de los viejos scripts CLEAR AB pero portables). | `file.read`, `terminal.exec` |

Todos funcionan **sin root, sin Termux y sin instalar nada**: usan lo que OpenManager ya trae (`apktool`, `om-box`, el shell del teléfono).

## Cómo trabajar con ellos

- **PairIP**: *Scan PairIP* te dice qué hay dentro; *Bypass PairIP* produce `<nombre>-pairip-bypass.apk` **sin firmar** → fiírmalo con el firmador de OpenManager (info del APK → Firmar) e instálalo. Revisa el smali parcheado: los parches son genéricos (`pairip` → `bypassed`), cada app es un mundo.
- **Root detect / SSL pinning**: los parches de smali son rápidos y orientivos; para algo fino usa el editor DEX/Smali de OpenManager. El `network_security_config.xml` generado sí es una solución completa: referencialo con `android:networkSecurityConfig="@xml/network_security_config"`.
- **run-shell**: tus scripts `.sh` aparecen con la acción *Run Shell Script* al mantener pulsado el archivo.

## Compilar y validar

```
python3 scripts/make_assets.py      # genera icon.png y preview.png (necesita Pillow)
python3 scripts/build_registry.py   # construye dist/*.omplugin y registry.json
python3 scripts/build_registry.py --check   # comprueba que están al día
```

## Verificación en un emulador Android (CI)

Como hace OpenManager, este repo levanta un **emulador Android en GitHub Actions**
(`.github/workflows/emulator.yml`, pixel_6 / API 29), instala el APK oficial de
OpenManager y ejecuta **cada acción de cada plugin** contra archivos de prueba:
`tools/simulate_command.py` sustituye los placeholders igual que la app
(`buildSafeCommand`) y `tools/emulator-plugin-test.sh` corre el resultado en el
shell del teléfono con las propias herramientas de OM (`om-box` y su `apktool`,
sacados del APK instalado). Comprueba salidas reales (APKs recompilados, smali
parcheado, `network_security_config.xml`, cadenas extraídas…) y sube
capturas y logcat como artefacto. El workflow *Validate* además verifica que
`dist/` y `registry.json` estén al día en cada push.

El release de OM solo trae ABIs ARM, y una imagen x86_64 puede negarse a
instalarlo; por eso la instalación es *best effort*: si el APK no entra, su
`apktool` se ejecuta igualmente desde el APK empujado al dispositivo
(`app_process` con `CLASSPATH`), y las capturas muestran la pantalla del
emulador en vez de la de OM.

El formato completo está en [SCHEMA.md](SCHEMA.md). Cada `.omplugin` es un ZIP reproducible (entradas sin comprimir, marca fija) con `manifest.json` e `icon.png`; el `registry.json` de la raíz indexa todo con su SHA-256.

## English summary

Reverse-engineering plugins for OpenManager: **PairIP bypass** (scan + apktool-based patch for Google's VM-based Play protection), **root-detection bypass** for smali, **SSL-pinning bypass** (network security config generator, pin stripper, smali marker patcher), **app ID editor** (show / change / randomize app identifiers), **APK strings extractor**, offline **text tools** for the editor (SHA-256/Base64/URL) and a **shell script runner**. All declarative `.omplugin` packages following the official schema v1, verified with SHA-256, no root or Termux needed, and every terminal command is tested on a real Android emulator in CI. Add the repo `anhot11/OMREA-Plugins` in OpenManager's *Tools → Extensions & Themes → Repos*.
