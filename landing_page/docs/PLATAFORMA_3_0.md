# Majes Alerta 3.0 — alcance funcional, técnico y validación

La versión 3.0 extiende la entrega 2.1 con análisis preventivo, reactivo y predictivo experimental, diagramas y un ciclo de decisiones trazable. Conserva Python, SQLite, JavaScript, Leaflet y Android/Kotlin. No requiere servicios ni librerías nuevas para los modelos analíticos y gráficos.

## Recorrido de uso

1. Iniciar `python server.py` desde `landing_page` y abrir `/panel`.
2. Seleccionar zona, periodo, familia, modalidad y franja. La URL, los indicadores y las exportaciones conservan la selección.
3. Consultar Territorio, Tiempo, Modalidades, Comparar zonas y Proyección. Tiempo incluye matriz y perfil horario radial; Comparar zonas incluye barras, radar y vecinas.
4. Abrir `/analisis` e ingresar con el acceso del demo o una cuenta individual.
5. Alternar Preventivo, Reactivo, Predictivo y Datos y trazabilidad.
6. Registrar una acción preventiva, atender una alerta o ejecutar un entrenamiento. Consultar sus evidencias y su historial.
7. En Predictivo, entrenar y evaluar explícitamente; revisar el modelo frente a la línea base, los intervalos y los criterios de aprobación. Los experimentos sintéticos nunca permiten aprobación operativa.

La portada y el dashboard permanecen separados. La aplicación móvil conserva su función de captura y envío, con idempotencia y precisión GPS.

### Lectura orientada a decisiones

Los tres modos comienzan con una pregunta y una explicación de su utilidad. Antes de los gráficos, Preventivo presenta qué encontró en cada zona, qué significa, qué acción considerar y cómo evaluar el resultado. La propuesta permite indicar responsable, fecha y horario antes de registrarla; guardar una acción no comunica una orden al municipio. Reactivo separa los reportes recientes y aumentos inusuales de los avisos de planificación, y explica el motivo y siguiente paso de cada aviso. Predictivo resume el volumen de siete días, su incertidumbre y si el resultado se puede utilizar; explica el error frente a una referencia sencilla en unidades de reportes por zona y día.

Las lecturas usan directamente los resultados calculados, sin depender de una llamada a un proveedor de texto. Los gráficos de comparación y los controles técnicos quedan como evidencia desplegable. Las muestras escasas no producen una recomendación de refuerzo; los experimentos con datos ficticios no se presentan como fundamento para asignar recursos.

## A. Diagnóstico y cambios que lo resuelven

El sistema original combinaba DBSCAN espacial, agregados y reglas con una explicación opcional por Claude. Esa explicación no era un predictor. La versión 2.1 corrigió caché, filtros, rangos monetarios, reintentos y coherencia de consulta; esta versión añade los servicios analíticos y operativos que faltaban.

| Necesidad | Implementación 3.0 | Evidencia principal |
| --- | --- | --- |
| Prevención | Recurrencia, tendencia, horarios, días y priorización por zona | `intelligence.analyze_zones` |
| Reacción a nuevos datos | Señales por reportes graves recientes y anomalías históricas | `reactive_signals`, `Monitor` |
| Alertas atendibles | Persistencia, deduplicación, prioridad, responsable, nota y estado | `alerts`, `/api/admin/alerts/update` |
| Predicción | Poisson entrenable, línea base y evaluación temporal/geográfica | `forecasting.py` |
| Incertidumbre | Intervalos de conteo por zona y cobertura empírica | `interval`, `train_and_validate` |
| Patrones cercanos | Vecinas por cuadrícula y correlación semanal condicionada a historia | `analyze_zones` |
| Visualización | Radial horario, radar comparativo, barras, matriz, curvas e intervalos | `web/charts.js` |
| Respuestas fundamentadas | Separación entre cifras calculadas y propuestas lingüísticas | `ai_analysis.py` |
| Calidad | Faltantes, duplicados, demoras, geografía, precisión GPS, distribución y cobertura | `quality_report`, tabla `coverage` |
| Seguimiento | Acciones con filtros, autor y referencia a alerta o análisis | `actions.py`, tabla `actions` |
| Trazabilidad | Revisión por actor, modelos, predicciones, explicaciones y bitácora | `history`, `model_runs`, `prediction_runs`, `analysis_runs`, `audit_log` |
| Seguridad y mantenimiento | Cuentas con roles, hash de contraseñas, límites de solicitudes y respaldo privado | `operations.py`, `maintenance.py` |
| Rendimiento | Candidatos espaciales, un DBSCAN por agregación y revisión paginada | `analytics.py`, `/api/admin/reports` |

## B. Mejoras funcionales y de interpretación

La ficha de zona integra su situación, patrones, evidencia y límites. Las alertas operativas conservan el historial de la zona y todas las modalidades; este alcance se declara expresamente. Los patrones y modelos sí aplican familia, modalidad y franja.

La vista descriptiva del dashboard conserva días calendario hasta hoy inclusive. El motor preventivo usa días completos hasta ayer: sus fechas se muestran por separado para evitar comparar silenciosamente un día parcial con días completos. La evaluación de acciones también excluye hoy.

La cobertura se registra mediante intervalos con procedencia y justificación. Los intervalos del generador son `demo`, y nunca equivalen a observación de campo. La migración reconoce únicamente la semilla anterior de 180 IDs `MJ-DEMO-*` para declarar su intervalo sintético. No inventa cobertura real para otras bases.

## C. Modelos preventivo, reactivo y predictivo

### Preventivo

- Agrupa por celdas estables y semanas completas.
- Describe recurrencia cuando al menos dos de cuatro semanas contienen tres reportes cada una.
- Compara dos pares de semanas: un cambio de al menos 25 % y tres reportes, con al menos doce reportes y cobertura suficiente, genera una tendencia por reglas.
- Muestra la franja y el día predominantes como conteos, sin convertirlos en tasas por exposición.
- Permite registrar una revisión preventiva con responsable, periodo e indicador. Señala las acciones existentes para evitar repeticiones.

### Reactivo

- Los reportes graves recibidos en las últimas 24 horas pueden generar alertas; los pendientes se identifican como provisionales.
- La anomalía compara los últimos siete días completos con cuatro semanas previas. Requiere cobertura completa y al menos cinco reportes en la referencia.
- El umbral es el mayor entre media + dos desviaciones y media + tres reportes. Es una regla exploratoria, no una prueba de significancia ni un detector validado sobre criminalidad.
- El monitor se ejecuta cada cinco minutos y se despierta al registrar o revisar reportes. No llama al proveedor de lenguaje ni entrena automáticamente modelos.
- Las alertas persistentes no se duplican por cada recálculo. Las decisiones humanas se conservan; las pendientes cuyo motivo desaparece pasan a vencidas.

### Predictivo

Objetivo: estimar conteos futuros de reportes revisados por zona durante siete días, desde mañana. No estima riesgo individual ni la probabilidad de un delito.

El modelo es una regresión Poisson con enlace log y regularización L2 fija. Su implementación de referencia usa Newton con búsqueda de paso, convergencia y artefactos JSON inspeccionables.

Variables: rezagos de uno y siete días, medias de siete y veintiocho días, media reciente de vecinas y calendario semanal cíclico. Las variables de conteo usan `log1p`. Las relaciones espaciales utilizan únicamente celdas contiguas, sin atributos personales.

La línea base es la media de los cuatro mismos días de semana anteriores. Se conservan tres evaluaciones cronológicas de siete días y una evaluación geográfica exploratoria que excluye una zona del ajuste, manteniendo historia local conocida. Se muestran MAE, RMSE, devianza Poisson, mejora relativa y cobertura de intervalos.

Los estados de revisión se reconstruyen según la información disponible en cada emisión. No se utiliza una validación posterior como si ya fuera conocida. Se separan dos días de maduración de etiquetas. Los pronósticos de cada partición son recursivos y no incorporan observaciones de sus días futuros.

Los intervalos aproximados del 80 % usan conteos Poisson y una dispersión residual estimada solo con entrenamiento, mediante cuantiles de una distribución binomial negativa cuando hay sobredispersión. Esto no equivale a haber ajustado un segundo modelo binomial negativo. No incorporan incertidumbre de parámetros ni aseguran cobertura bajo cambios de distribución. El agregado de zonas conserva solo valores esperados: no suma intervalos marginales como si fueran un intervalo conjunto.

El entrenamiento requiere al menos 50 reportes y un intervalo cubierto que permita 28 días de rezagos, 14 de ajuste, 21 de evaluación y dos de maduración. Estos mínimos permiten ejecutar el experimento; no certifican confiabilidad.

Las puertas iniciales de aprobación exigen datos reales, cobertura de campo, noventa días, doscientos eventos en el intervalo, convergencia, mejora MAE de al menos 5 %, mejora en dos de tres particiones, cobertura de intervalo entre 65 y 95 % y trazabilidad de revisión. Son criterios del proyecto para revisar con especialistas, no estándares universales. El administrador debe aprobar explícitamente. La evaluación debe estar vigente y corresponder a las mismas huellas de datos, historial y cobertura.

Los datos sintéticos bloquean siempre la aprobación. Un candidato real no aprobado tampoco se publica como operativo. Una aprobación vence a los siete días. Los modelos y predicciones conservan versiones y huellas, y pueden exportarse para inspección.

### Comparación de alternativas

| Alternativa | Decisión | Razón |
| --- | --- | --- |
| Reglas + DBSCAN | Integradas | Explican recurrencia, gravedad y concentración con las variables existentes. |
| Referencia estacional | Integrada | Comparador sencillo y auditable para comprobar si ML aporta valor. |
| Poisson regularizado | Integrado experimentalmente | Conteos no negativos, pocos parámetros y compatibilidad con Python existente. |
| Binomial negativa ajustada | Alternativa a evaluar | Adecuada si la sobredispersión exige un modelo completo; el intervalo actual solo aproxima dispersión. |
| Random Forest / gradient boosting | Alternativas futuras | Solo justificadas si hay más datos y mejora temporal/geográfica reproducible. |
| Isolation Forest | Alternativa futura | Requiere ventanas multivariables representativas y evaluación de falsas alertas. |
| ARIMA / Prophet | Comparadores posibles | Mejor evaluar primero series agregadas con historia y estacionalidad suficientes. |
| HDBSCAN | Alternativa condicionada | Solo si la densidad variable causa problemas comprobados a DBSCAN. |
| K-Means | Sin selección inicial | Obliga a particionar y elegir K; no sustituye la detección de concentraciones con ruido. |
| LSTM / GRU | Sin justificación actual | Escasez de secuencias y costo de mantenimiento superior al beneficio demostrado. |
| Jerárquico espaciotemporal | Alternativa avanzada | Puede compartir información entre zonas, con mayor complejidad y requisitos de validación. |

## D. Arquitectura

```mermaid
flowchart TD
    A[Android / formulario] --> B[API: validación e idempotencia]
    B --> C[(SQLite)]
    C --> D[Revisión humana y cobertura]
    D --> E[Motor preventivo y reactivo]
    E --> F[Alertas persistentes]
    D --> G[Entrenamiento y evaluación temporal]
    G --> H[Registro de modelos y predicciones]
    E --> I[Resultados analíticos verificables]
    H --> I
    I --> J[Explicación local o Claude]
    I --> K[Dashboard y diagramas]
    J --> K
    K --> L[Decisión y acciones]
    L --> C
```

`intelligence.py` calcula evidencia; `forecasting.py` ajusta y evalúa; `operations.py` persiste, programa y aplica las condiciones de aprobación; `ai_analysis.py` genera explicación y acciones propuestas. El proveedor no genera las estadísticas oficiales de la pantalla.

## E. UX y visualizaciones

| Vista | Pregunta | Datos e interpretación |
| --- | --- | --- |
| Radial horario | ¿A qué horas se acumulan reportes? | Longitud proporcional al conteo, con tabla equivalente. |
| Radar | ¿En qué difieren dos zonas? | Reportes, daño, recurrencia y daño reciente, expresados como porcentaje del máximo del filtro. Se muestran valores crudos y referencias. |
| Barras por zona | ¿Qué zonas priorizar? | Mismo periodo y filtros, orden por daño y conteo visible. |
| Matriz día/hora | ¿Qué patrones temporales aparecen? | Conteos del periodo; no probabilidades. |
| Serie reactiva | ¿Cambió el comportamiento reciente? | Semanas observadas y referencia histórica, con umbral y suficiencia explícitos. |
| Proyección | ¿Qué volumen se estima? | Poisson frente a línea base e intervalos por zona. |
| Escenario | ¿Qué implicaría otro volumen reportado? | Factor elegido por el usuario, sin intervalos ni atribución causal. No es un nuevo modelo validado. |
| Línea de alertas | ¿Qué requiere revisión y qué se hizo? | Estado, prioridad, evidencia, responsable y fechas. |
| Diagrama de arquitectura | ¿Cómo se produce un resultado? | Flujo real implementado, disponible en Metodología. |

Los gráficos son SVG locales con tablas alternativas. Los modos usan controles de pestaña con teclado, el menú móvil es desplegable y la selección de zona tiene alternativa al mapa. Se respetan preferencias de movimiento reducido. No se afirma conformidad WCAG certificada ni una puntuación SUS sin participantes.

Los PDF incorporan comparación territorial, radar, perfil radial y proyección disponible con referencias. El CSV mantiene zona y filtros. La bitácora y los artefactos de modelos se consultan en el módulo privado.

## F. Estado anterior frente al actual

| Componente | Antes | Ahora | Beneficio | Complejidad / prioridad |
| --- | --- | --- | --- | --- |
| IA | Explicación y reglas sin servicios operativos | Modos preventivo, reactivo y predictivo experimental | Decisiones sustentadas | Media-alta / principal |
| Alertas | Listas calculadas al consultar | Monitor, persistencia y seguimiento | Revisión oportuna y trazable | Media / principal |
| Resultados | Mapas y agregados | Diagramas y perfiles comparativos | Interpretación por zona | Media / principal |
| Modelos | Sin entrenamiento ni versionado | Ajuste, evaluación, registros e intervalos | Experimentación reproducible | Alta / condicionada a datos |
| Acciones | Cohortes parcialmente comparables | Días completos y filtros persistidos | Comparaciones coherentes | Media / principal |
| Calidad | Presencia de campos | Cobertura, demoras y controles adicionales | Evitar conclusiones con datos insuficientes | Media / principal |
| Seguridad | Contraseña compartida | Cuentas individuales, roles y auditoría | Responsabilidad y control | Media / previa a piloto real |
| Mantenimiento | Sin respaldo integrado | Backup consistente e inspección | Recuperación verificable | Baja / previa a piloto real |

## G. Correspondencia con las cinco fases

1. **Corrección y optimización:** caché, filtros, valores, UIT, idempotencia, un DBSCAN por agregación, candidatos espaciales y revisión paginada.
2. **Análisis y visualización:** selección compartida, diagramas, comparación, vecinas, evidencia y exportaciones.
3. **Prevención y reacción:** reglas, detección histórica, monitor, estados de alerta y vínculo con acciones.
4. **Predicción y validación:** entrenamiento explícito, línea base, particiones temporales, prueba geográfica exploratoria, intervalos, versiones y condiciones de aprobación.
5. **Integración y pruebas:** pruebas unitarias, HTTP, permisos, respaldo, navegación, diagramas, entrenamiento, alertas y acciones en navegador.

La recopilación de datos reales, evaluación de campo, usabilidad con participantes y comprobaciones con cuentas externas requieren evidencia externa; no se simulan ni se declaran completadas.

## H. Referencias verificables

- [Ester et al., DBSCAN, KDD 1996](https://cdn.aaai.org/KDD/1996/KDD96-037.pdf): agrupación espacial con ruido; no sustenta predicción por sí sola.
- [Cameron y Trivedi, Count Data Regression Made Simple](https://cameron.econ.ucdavis.edu/racd/simplepoisson.pdf): base de la regresión de conteos con enlace log.
- [statsmodels: modelos de conteo](https://www.statsmodels.org/stable/discretemod): Poisson y binomial negativa como alternativas estadísticas.
- [scikit-learn: validación temporal](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.TimeSeriesSplit.html): separación cronológica y prevención de entrenamiento con información futura.
- [Mohler et al., 2011](https://www.mshort9.math.gatech.edu/papers/crime3.pdf): antecedente espaciotemporal; no implica transferibilidad automática a Majes.
- [Ensign et al., 2018](https://proceedings.mlr.press/v81/ensign18a.html): riesgos de realimentación entre asignación operativa y registros observados.
- [WCAG 2.2](https://www.w3.org/TR/WCAG22/): referencia de accesibilidad para controles, color y alternativas textuales.
- [Anthropic: salidas estructuradas](https://platform.claude.com/docs/en/build-with-claude/structured-outputs): estructura de respuesta, separada de la validación de evidencia.

## Validación reproducible

Comprobación de esta entrega: 91 pruebas Python y 19 pruebas JavaScript aprobadas. El recorrido automatizado en Edge también aprobó selección por zona, gráficos radial y radar, navegación móvil, descarte de respuestas desactualizadas, descarga PDF, entrenamiento y evaluación temporal, escenario, bloqueo de aprobación sintética, recepción de reportes, seguimiento de alertas, acción vinculada, paginación, respaldo privado y diagrama de metodología, sin excepciones JavaScript. Esto comprueba los flujos del demo; no mide eficacia predictiva en campo.

Desde `landing_page`:

```powershell
python -B -m unittest discover -s tests -v
node --test tests/query-state.test.mjs tests/charts.test.mjs tests/intelligence-reading.test.mjs
```

El recorrido de navegador está en `tests/browser-smoke.mjs`. Requiere un servidor de prueba y Edge/Chromium con depuración CDP local. Variables opcionales: `MAJES_TEST_BASE`, `MAJES_CDP`, `MAJES_ARTIFACT_DIR`, `MAJES_TEST_PASSWORD`. Sus artefactos se escriben por defecto en una carpeta temporal. La prueba simula únicamente la respuesta lingüística para verificar carreras; no consume créditos externos. El entrenamiento estadístico, las alertas, las acciones y los respaldos se ejecutan contra el backend real de prueba.

Comprobación de respaldos sin sobrescribir destinos:

```powershell
python maintenance.py backup --db data/demo.sqlite3 --out respaldos/copia_nueva.sqlite3
python maintenance.py check --db respaldos/copia_nueva.sqlite3
```

La descarga privada del respaldo requiere rol administrador y contiene reportes y evidencias. Debe conservarse en almacenamiento protegido.

## Límites de entrega y operación

- Los datos incluidos siguen siendo los 180 casos ficticios del generador. No hay precisión de campo medida ni modelo operativo aprobado.
- Los umbrales iniciales de reglas y aprobación deben calibrarse con especialistas y datos representativos; una correlación, una caída de reportes o un mejor MAE no demuestra causalidad.
- El backend sigue siendo un servidor local de demostración. Antes de un despliegue real requiere servidor de aplicación adecuado, HTTPS, política de datos, pruebas de carga y revisión de seguridad. No se ha desplegado a un servicio externo.
- SQLite sigue siendo apropiado para este alcance. PostGIS, colas distribuidas y otros algoritmos se justificarían por necesidades medidas.
- Las llamadas reales a Claude y Google Maps necesitan credenciales y validación externa; las pruebas no utilizaron cuentas de pago.
- Se intentó la prueba Android con Gradle 9.6, caché temporal y resolución de dependencias, pero el entorno no resolvió el plugin Foojay 1.0.0. El plugin existe en el [portal oficial](https://plugins.gradle.org/plugin/org.gradle.toolchains.foojay-resolver-convention); no se cambió arbitrariamente su versión para ocultar el problema. La compilación y prueba en dispositivo sigue sin comprobarse.
