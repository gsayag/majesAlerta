# Majes Alerta

Prototipo académico (UNSA · GSTI) para registrar reportes de robos y hurtos en Majes, Arequipa, revisarlos y analizarlos por zona y horario. Usa datos ficticios.

| Carpeta | Contenido |
| --- | --- |
| `landing_page/` | Servidor (Python) y web |
| `app_mobil/` | App Android (Kotlin) |

## 1. Web y servidor

**Requisito:** Python 3.10 o superior. No necesita instalar paquetes.

```bash
cd landing_page
python3 server.py
```

En Windows: `py -3 server.py`.

Abrir **http://localhost:8000**. Para detenerlo: Ctrl+C.

- **Acceso de administración:** contraseña `MajesDemo2026!`.
- **Datos de ejemplo:** la primera ejecución crea `data/demo.sqlite3` con 180 reportes ficticios.
- **Escenario ampliado (opcional):** 10 000 reportes ficticios de 18 meses, que se eligen en el filtro «Conjunto de datos».
  ```bash
  python3 generate_demo.py --db data/scenarios-v4.sqlite3
  ```
- **Puerto ocupado:** `python3 server.py --port 8001`.

## 2. App Android

**Requisitos:** Android Studio reciente, Android SDK Platform 37 y JDK 25 (Gradle lo descarga si falta).

1. Abrir la carpeta `app_mobil` en Android Studio y esperar la sincronización de Gradle.
2. Ejecutar en un emulador o en un celular.
3. Conectar con el servidor:
   - **Emulador:** funciona con `python3 server.py` (usa `http://10.0.2.2:8000`).
   - **Celular físico** en la misma Wi-Fi: iniciar `python3 server.py --host 0.0.0.0` y en la app, *Ajustes → Dirección del servidor*, escribir `http://IP_DE_LA_PC:8000`.

APK por línea de comandos: `cd app_mobil && ./gradlew assembleDebug` (en Windows `gradlew.bat`). Queda en `app/build/outputs/apk/debug/`.

## 3. Pruebas

```bash
cd landing_page
python3 -m unittest discover -s tests
node --test tests/query-state.test.mjs tests/charts.test.mjs tests/intelligence-reading.test.mjs
```

App: `cd app_mobil && ./gradlew test`.

## 4. IA (opcional)

El análisis funciona sin IA. Para que Claude redacte las explicaciones:

```bash
pip install anthropic
ANTHROPIC_API_KEY=tu_clave python3 server.py
```

Más detalles en `landing_page/README.md`.
