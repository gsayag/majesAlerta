> Registro de la entrega 2.1. La implementación actual incorpora los tres modos analíticos y diagramas descritos en [PLATAFORMA_3_0.md](PLATAFORMA_3_0.md).

# Majes Alerta 2.1: coherencia y análisis por zona

Implementación de las correcciones prioritarias y del dashboard por zona, sobre Python/SQLite y JavaScript existentes. Los datos siguen siendo ficticios. No se ha entrenado ni habilitado un modelo predictivo.

## Recorrido

1. Abrir `/panel` y seleccionar una celda desde el mapa o desde el selector accesible Zona.
2. Indicadores, matriz, modalidades, recurrencia y comparación temporal usan la misma selección.
3. El mapa mantiene las demás celdas publicables para cambiar de selección. En la capa Celdas se resalta la seleccionada; la leyenda distingue el alcance del mapa del de los gráficos.
4. La lectura lateral muestra evidencia calculada, acciones a considerar, cobertura desconocida y el motivo de indisponibilidad predictiva.
5. La URL conserva periodo, familia, modalidad, franja y zona. El enlace al análisis privado lleva esos filtros.
6. PDF y CSV conservan el contexto de la consulta. Si la consulta falla se limpian los resultados y se deshabilitan las exportaciones.

El menú se despliega con un botón en pantallas pequeñas. El selector de zona ofrece una alternativa al mapa para teclado.

## Contrato de consulta

`GET /api/stats?days=30&family=hurto&subtype=all&band=all&zone=Celda%20E4`

El filtro de familia se aplica en el servidor antes del análisis territorial. `zone=all` conserva el panorama completo. Una zona requiere al menos tres reportes revisados dentro de los filtros actuales. Los totales y la serie del periodo anterior se reservan si esa zona tiene de cero a dos reportes anteriores. La agregación no garantiza anonimato frente a consultas repetidas: este prototipo sigue destinado a datos ficticios.

La respuesta añade `zone`, `family`, `zone_options`, `map_cells`, `interpretation`, `coverage` y `forecast`. `coverage.observed_days` es nulo porque no existe un registro de cobertura; `forecast.available` es falso.

## Captura e idempotencia

`POST /api/reports` admite estos campos adicionales:

| Campo | Contrato |
| --- | --- |
| `client_request_id` | Opcional para clientes anteriores; de 32 a 128 caracteres alfanuméricos, guion o guion bajo. Debe ser aleatorio y persistente para cada envío. |
| `location_accuracy` | Precisión declarada en metros, opcional. |
| `location_source` | `gps`, `manual` o `demo`, opcional. |
| `value_basis_year` | Referencia de los rangos de valor: 2025 o 2026. Por defecto 2026 para clientes sin este campo. |

El mismo identificador y contenido devuelve el mismo ID, seguimiento y estado, sin crear otro historial ni evidencia. Cambiar el contenido conservando el identificador produce un error 400. La transacción inmediata y el índice único también cubren reintentos concurrentes.

Android persiste el identificador antes de enviar y transmite precisión y procedencia GPS. Los reportes antiguos pendientes reciben un identificador al primer reintento con esta versión. Esto no puede deduplicar retroactivamente envíos realizados antes de esta mejora. El formulario web conserva la clave mientras el contenido no cambie y la página siga abierta.

## Reglas, clasificación y migración

- Se conserva el valor declarado para vehículos/autopartes. La modalidad mantiene una señal de revisión, pero no se inventa el importe ni se describe automáticamente como robo de un vehículo completo.
- La UIT de 2026 es S/ 5 500, con referencia de 10 % equivalente a S/ 550. Fuente: [DS 301-2025-EF](https://www.gob.pe/institucion/mef/normas-legales/7540449-301-2025-ef).
- La migración conserva los rangos existentes con referencia 2025 (el código anterior usaba S/ 535). Los registros nuevos y la nueva semilla usan referencia 2026. Las clasificaciones confirmadas se conservan.
- Si el rango declarado cruza el umbral aplicable al año del hecho, la sugerencia indica confianza baja y solicita el importe exacto. La figura sigue siendo orientativa.
- Las acciones distinguen descenso similar, evolución menos favorable y ausencia de base comparativa. Los porcentajes se contrastan en puntos porcentuales; no son pruebas estadísticas ni evidencia causal.
- Los indicadores recomiendan comparar 28 días con los 28 anteriores, conservando franja y zona. La evaluación sigue incluyendo el día actual, que puede estar incompleto; requiere interpretación humana.
- DBSCAN se calcula una sola vez por agregación. Una consulta de zona calcula el panorama para navegación y el análisis de la zona.

## IA y caché

- Las cifras, diagnósticos, patrones e indicadores son calculados por el sistema. Claude puede proponer acciones; la aplicación valida su estructura y conserva las cifras calculadas.
- El proveedor recibe categorías de acciones y roles institucionales de una lista cerrada. No recibe títulos ni responsables libres de las acciones internas.
- La caché incorpora contenido de reportes y acciones, evaluación, fecha, zona, filtros, modelo y versión de análisis. Se eliminan entradas vencidas y se limita su cantidad a 128.
- La llamada al proveedor no mantiene el bloqueo global de caché.
- Cambiar filtros invalida el resultado visible y las solicitudes anteriores. Con el SDK instalado se solicita un nuevo análisis de forma explícita. El SDK instalado no garantiza credenciales válidas.

## Validación de esta entrega

Desde `landing_page`:

```powershell
python -B -m unittest discover -s tests -v
node --test tests/query-state.test.mjs
```

Resultado: 76 pruebas Python y 6 pruebas JavaScript correctas. Node se usa para estas pruebas; el demo conserva su funcionamiento sin Node.

Además, se probó en Edge headless sobre una base temporal: carga del dashboard, selección por mapa y selector, KPI y URL, CSV, generación y descarga de PDF, ausencia de desbordamiento de página a 390 px, limpieza al consultar una zona no publicable, descarte de una respuesta de IA retrasada tras cambiar filtros y recorrido de análisis por reglas. Las pruebas de IA no consumieron créditos.

No se verificaron una cuenta real de Claude, Google Maps con clave ni el recorrido en teléfono físico. Se intentó `testDebugUnitTest` con Gradle 9.6 en modo offline y caché temporal: la configuración no pudo resolver `org.gradle.toolchains.foojay-resolver-convention:1.0.0`. Los cambios Kotlin requieren compilación y pruebas en Android Studio con las dependencias y el toolchain del proyecto. No se ha realizado validación predictiva, evaluación SUS ni certificación de seguridad de producción.
