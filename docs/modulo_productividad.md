# Módulo de agendas y productividad

Cómo funcionaría en LUNA la conexión con las agendas de consulta, el aviso cuando un profesional cancela y el indicador mensual de productividad. La demo lo muestra con datos simulados en **Agendas de consulta** (perfil de coordinación) y **Productividad** (perfil de gerencia).

> Estado: diseño para validar con la clínica. Las normas citadas están **por verificar** con el área jurídica antes de construir la lógica que dependa de ellas.

## 1. Qué resuelve

| Necesidad | Qué hace LUNA |
|---|---|
| Ver turno y consulta juntos | Un solo calendario por profesional: el turno del cuadro (hospitalización) y sus bloques de consulta, sin cruces. |
| Cancelaciones que nadie mide | Cuando un profesional avisa que no viene, LUNA le muestra en ese momento cuántas citas se caen y cuáles son sensibles, y deja a coordinación un plan de reubicación listo para aprobar. |
| Evaluar con datos | Un indicador mensual por profesional, explicable y que no premia hacer consultas más cortas. |
| Pagar a contratistas por lo cumplido | Para prestación de servicios, la liquidación sale de las actividades del contrato cumplidas en el mes. |

Contexto de la clínica: entidad pública con personal de **planta** y por **prestación de servicios**. Avisos por **WhatsApp**, con **correo** como alternativa. No se instala ninguna aplicación.

## 2. Integración con las agendas

LUNA no reemplaza el sistema de agendamiento de la clínica. Lo lee y propone cambios.

### Opciones de conexión (de mejor a más simple)

| Opción | Cómo | Frecuencia | Cuándo usarla |
|---|---|---|---|
| A. API del sistema de agendamiento | Lectura de agendas, espacios y citas. Si el sistema maneja el estándar HL7 FHIR, los recursos `Schedule`, `Slot` y `Appointment`. | Casi en línea (cada 5 a 15 min) | El proveedor del sistema expone servicios web. |
| B. Exportación programada | El sistema deja un archivo (CSV o Excel) en una carpeta segura (SFTP). | Cada hora o cada noche | No hay API, pero el sistema puede exportar reportes. |
| C. Vista de solo lectura | Una vista en la base de datos del sistema, con usuario de solo lectura y solo los campos acordados. | Cada 15 min | El área de sistemas de la clínica lo permite. |

Regla de Joint: acceso de **solo lectura** por defecto. Escribir en la agenda (mover una cita) solo se habilita en una segunda fase, por una ruta auditada y con aprobación de una persona.

### Campos que se necesitan (y los que no)

| Se necesita | No se necesita |
|---|---|
| Profesional, fecha, hora de inicio y fin de la cita | Nombre, documento o teléfono del paciente en LUNA (se usa un seudónimo) |
| Tipo de cita (primera vez, control, post egreso, psicoterapia) | Diagnóstico |
| Estado (agendada, atendida, no asistió, cancelada y por quién) | Contenido de la historia clínica |
| Nivel de prioridad clínica (alta, media, normal) que marca el profesional | Motivo de la cancelación personal |
| Fecha y hora de cierre del registro clínico de la atención | |
| Bloques de agenda abiertos por profesional | |

El contacto del paciente para avisarle de la nueva hora lo resuelve el sistema de la clínica o el equipo de citas. LUNA entrega el seudónimo y la nueva hora; quien tiene el dato de contacto envía el mensaje. Si la clínica autoriza que LUNA envíe el aviso, el teléfono viaja cifrado y no se guarda.

### Unión con el cuadro de turnos

Cada profesional tiene un solo calendario. Si tiene turno de mañana en hospitalización, su consulta va en la tarde. Cuando cambia el cuadro (un intercambio, una novedad), LUNA revisa que no choque con citas ya agendadas y avisa antes de aprobar.

## 3. Flujo de cancelación

```mermaid
sequenceDiagram
    participant P as Profesional (WhatsApp o correo)
    participant L as LUNA
    participant C as Coordinación
    participant A as Equipo de citas
    P->>L: "No puedo atender el 11, es personal"
    L->>L: Busca citas y turno de ese día, arma plan
    L->>P: Impacto: 8 citas, 3 sensibles, turno sin reemplazo. ¿Confirma?
    P->>L: Confirma
    L->>C: Plan de reubicación para aprobar
    C->>L: Aprueba (o ajusta)
    L->>A: Lista de pacientes con nueva hora
    A->>A: Aviso al paciente (WhatsApp o correo); llamada a prioridad alta
```

1. **Aviso.** El profesional escribe por WhatsApp o correo. También puede hacerlo coordinación desde el panel.
2. **Impacto inmediato al profesional.** Antes de confirmar ve cuántas citas se caen, cuáles son de pacientes sensibles (con el motivo clínico, porque son sus pacientes) y si deja un turno sin cubrir. El objetivo es que la decisión se tome viendo el efecto, no castigar.
3. **Plan automático.** Reglas iniciales, configurables por la clínica:
   - Prioridad alta: verla lo antes posible, máximo en 3 días, aunque sea con un colega del mismo cargo. Primero se busca la misma hora del mismo día con otro profesional.
   - Prioridad media (7 días) y normal (15 días): primero el mismo profesional otro día, por continuidad del tratamiento; si no hay espacio en el plazo, un colega.
   - Sin espacio dentro del plazo: el paciente queda en la lista para que el equipo de citas lo llame.
   - El turno de hospitalización se resuelve con el motor del cuadro (reemplazos que no rompen reglas). Si nadie puede, queda en «Para revisar».
4. **Aprobación.** Coordinación ve el plan con el nivel de prioridad, **sin el motivo clínico**, y lo aprueba o ajusta.
5. **Aviso al paciente.** WhatsApp o correo con la nueva hora; los de prioridad alta reciben además una llamada.
6. **Registro.** Queda la cancelación con cuántos días de aviso tuvo. El motivo se guarda solo como «personal».

## 4. Indicador mensual de productividad

### Componentes

| Componente | Peso | Fórmula | Por qué |
|---|---|---|---|
| Cumplimiento de agenda | 40 % | atendidas ÷ (agendadas − inasistencias o cancelaciones del paciente − novedades aprobadas) | Mide lo que depende del profesional. |
| Pacientes prioritarios a tiempo | 30 % | prioritarios vistos dentro del plazo ÷ prioritarios que debían verse | En salud mental, la continuidad de los pacientes en riesgo importa más que el volumen. |
| Aviso oportuno | 15 % | cancelaciones propias avisadas con 48 h o más ÷ cancelaciones propias (100 % si no canceló) | Avisar a tiempo permite reubicar. |
| Historia clínica a tiempo | 15 % | atenciones con registro cerrado en 24 h ÷ atenciones | Calidad y requisito del registro. |

**Indicador = 100 × suma de (componente × peso)**, de 0 a 100.

Franjas iniciales: 85 o más «En meta», 70 a 84 «Para conversar», menos de 70 «Plan de apoyo». Pesos, plazos y franjas se configuran por la clínica y quedan versionados por fecha.

### Lo que se muestra pero no suma

- **Atenciones (volumen) y horas efectivas.** Sumar volumen premia consultas cortas, que en psiquiatría y psicología es justo lo contrario de lo que se quiere.
- **Ocupación de la agenda.** Depende de cómo la clínica asigna la demanda, no del profesional. Es un dato para gerencia (¿hay agendas subutilizadas?), no para evaluar a la persona.

### Ejemplo (demo, noviembre)

Dra. Gloria M.: 248 agendadas, 22 inasistencias del paciente, 16 cancelaciones propias con menos de 48 h y 2 con más.

- Cumplimiento = 208 ÷ 226 = 92 %
- Prioritarios = 25 ÷ 33 = 76 %
- Aviso oportuno = 2 ÷ 18 = 11 %
- Historia a tiempo = 184 ÷ 208 = 88 %
- Indicador = 0,40 × 92 + 0,30 × 76 + 0,15 × 11 + 0,15 × 88 = **74, «Para conversar»**

Dra. Inés V. tiene más atenciones que nadie (251), pero cierra a tiempo solo el 67 % de las historias: queda en 89. Dr. Hernán S. tiene la agenda menos ocupada (75 %) y aun así queda en 100, porque eso no depende de él.

## 5. Planta y prestación de servicios

El mismo dato sirve distinto según la vinculación. Esto hay que validarlo con el área jurídica y de talento humano de la clínica.

| | Planta | Prestación de servicios |
|---|---|---|
| Para qué se usa | Seguimiento mensual con el jefe y como insumo de la evaluación de desempeño. | Soporte del informe de supervisión y de la liquidación mensual. |
| Efecto en el pago | Ninguno: en una entidad pública el salario de planta es fijo. Solo podría alimentar un plan de incentivos si la entidad lo tiene. | Se paga por actividades cumplidas según el contrato (por ejemplo, valor por atención). Si cumple menos actividades, se paga menos porque se ejecutó menos, no como sanción. |
| Qué mide | El indicador completo. | Lo pactado en el contrato: actividades, entregables y obligaciones. El indicador puede acompañar como información. |
| Cuidado | La evaluación formal usa el sistema de evaluación que aplique a la entidad (carrera administrativa, por verificar). | Riesgo de **contrato realidad**: no tratar al contratista como empleado (horario impuesto, órdenes, llamados de atención, evaluación de desempeño). Las cancelaciones y el aviso se manejan como cumplimiento de las obligaciones del contrato. |

En la demo, la tarjeta de liquidación de un contratista muestra actividades pactadas, cumplidas, valor por actividad y valor a pagar (cifras ficticias).

## 6. Privacidad y uso justo

- **Datos de salud = datos sensibles** (Ley 1581 de 2012, por verificar alcance exacto). La clínica es responsable del tratamiento y Joint actúa como encargado, con contrato de transmisión de datos.
- **Minimización.** LUNA no guarda nombres, documentos ni diagnósticos de pacientes: usa seudónimos y un nivel de prioridad. El motivo clínico de la prioridad solo lo ve el profesional tratante.
- **Reserva de la historia clínica** (Resolución 1995 de 1999, por verificar). LUNA no lee la historia; solo la fecha de cierre del registro.
- **Motivos personales.** No se pregunta ni se guarda el motivo de una cancelación personal.
- **Acceso por rol.** Cada profesional ve su propio indicador y el detalle. El jefe inmediato ve su equipo. Gerencia ve los agregados y, para decisiones, el detalle individual. Todo acceso queda auditado.
- **Transparencia.** La fórmula, los pesos y las fuentes se publican al equipo antes de empezar a medir. Cada profesional puede pedir la corrección de un dato antes del cierre del mes.
- **Una persona decide.** El indicador es insumo para una conversación o una liquidación revisada por el supervisor. LUNA no toma decisiones laborales ni de pago por sí sola.
- **Periodo de prueba.** Se recomienda medir dos o tres meses sin consecuencias, para ajustar datos y pesos antes de usarlo en evaluaciones o pagos.

## 7. Qué necesitamos de la clínica

1. Qué sistema de agendamiento usan y si tiene API, exportación de reportes o acceso de solo lectura a la base.
2. Número de profesionales con agenda (psiquiatría, psicología, otros) y cuántos son de planta y cuántos por prestación de servicios.
3. Cómo definen hoy la prioridad clínica y si ya existe una marca de paciente en riesgo en el sistema.
4. Cómo pactan las actividades en los contratos de prestación de servicios (valor por atención, metas mensuales, otras obligaciones).
5. Si hay una meta o un indicador vigente que deba respetarse.
6. Quién avisa hoy a los pacientes y por qué canal.
7. Qué áreas aprueban el uso de los datos: jurídica, talento humano, oficial de protección de datos.

## 8. Fases

| Fase | Alcance |
|---|---|
| 1 | Lectura de agendas, calendario único con el cuadro, aviso de impacto y plan de reubicación que el equipo de citas aplica en su sistema. Indicador en modo prueba. |
| 2 | Indicador oficial, liquidación de prestación de servicios y reportes para supervisión y evaluación. |
| 3 | Escritura en la agenda por API auditada (mover la cita con aprobación) y aviso automático al paciente. |

## 9. Dónde está en el código

- Datos simulados: `fixtures/demo_agendas.json`.
- Lógica (agenda, plan de reubicación, indicador, liquidación): `app/demo/agendas.py`.
- Pantallas: `app/routes/agendas.py` y las plantillas `agendas.html`, `agenda_day.html`, `agenda_cancel.html` y `productivity.html` en `app/templates/demo/`.
