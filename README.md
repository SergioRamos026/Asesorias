# Asesorias

Aplicación de escritorio para administrar un negocio independiente de asesorías de matemáticas. La interfaz está en español y trabaja con pesos mexicanos, fechas DD/MM/AAAA y la zona horaria de Hermosillo como valor inicial. Los registros residen en una base SQLite local. La operación diaria funciona sin conexión.

## Ejecutar en Windows

### Con el ejecutable

En GitHub, abre **Actions → Compilar Asesorias para Windows** y selecciona una ejecución exitosa. Descarga el artefacto **Asesorias-Windows**, extrae el ZIP completo y ejecuta **Asesorias.exe**. Conserva la carpeta `_internal` junto al ejecutable. Para descargar artefactos, inicia sesión en GitHub con una cuenta que tenga acceso al repositorio.

### Desde el código fuente

Instala [Python 3.12 de 64 bits](https://www.python.org/downloads/windows/). Abre PowerShell en la carpeta del proyecto y ejecuta:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

La instalación inicial de dependencias requiere acceso al gestor de paquetes o a una colección local de paquetes previamente descargados. Si deseas abrir una base distinta, agrega `--database "D:\Asesorias\mi-base.sqlite3"` al último comando. La ruta predeterminada aparece en **Configuración → Seguridad y respaldos**. La base se crea y se migra al iniciar.

### Compilar el ejecutable

Desde PowerShell, en Windows con Python 3.12 de 64 bits:

```powershell
powershell -ExecutionPolicy Bypass -File .\build-windows.ps1
```

El script instala dependencias de compilación, ejecuta las pruebas y genera `dist\Asesorias\Asesorias.exe` con PyInstaller. Distribuye la carpeta completa. `-SkipInstall` usa un entorno virtual que ya tiene las dependencias. La política de ejecución de este comando se aplica al proceso de PowerShell que ejecuta el script.

## Manual de uso

1. **Configuración.** Revisa el nombre, los datos de contacto, la zona horaria, los métodos de pago, los niveles de dominio y la ubicación de los respaldos. La tabla oficial se carga al iniciar. Para cambiarla, guarda una nueva versión. Las reservas conservan la versión acordada.
2. **Alumnos, Grupos y Temas académicos.** Registra alumnos, organízalos en varios grupos si lo necesitas y crea tus propios temas y subtemas. Desde el expediente puedes revisar sesiones, asistencia, pagos, evaluaciones y progreso. Archiva los registros que ya no uses para conservar su historial.
3. **Agenda y Sesiones.** Selecciona a los alumnos que confirmaron y reserva una sesión de 60 a 180 minutos. La vista de calendario permite navegar por día, semana o mes y crear recurrencias. Antes de iniciar puedes revisar el efecto de un cambio de participantes y confirmar la nueva tarifa. Inicia la sesión para usar el temporizador, registra asistencia y retiros y autoriza extensiones por participante. Finaliza cuando termine la asesoría.
4. **Cancelaciones y reprogramaciones.** Abre la sesión, selecciona a quién afecta y registra el motivo y la decisión de cobro. El plazo inicial es de 12 horas. Para una reprogramación, el saldo aplicado se mueve al cargo nuevo según el importe que se deba en la nueva reserva. Confirma por separado cualquier cotización nueva para los demás alumnos.
5. **Finanzas.** Abre un cargo para recibir un pago parcial o total, aplicar saldo a favor o registrar un reembolso. Usa un anticipo independiente si aún no hay sesión. El dinero se registra al recibirlo y aplicar su saldo a una sesión no genera una segunda entrada de efectivo. Los ingresos por servicios se reconocen al finalizar la sesión. Consulta por separado gastos, efectivo, reembolsos, adeudos y saldos.
6. **Ejercicios y evaluaciones.** Crea ejercicios manualmente o mediante plantillas con parámetros, restricciones y una expresión de respuesta compatible con SymPy. Revisa la vista previa de cada ejercicio generado. Selecciona ejercicios para una práctica o un examen, produce versiones, captura respuestas y puntajes y guarda el solucionario por separado. Para actividades sin verificación compatible, captura y valida manualmente la respuesta.
7. **Inicio, Calculadora y Estadísticas.** Cambia las fechas para revisar resultados reales. La calculadora estima cotizaciones por modalidad, compara ingresos con el salario de referencia y copia texto para WhatsApp. Para metas, registra su periodo e importe en **Estadísticas y proyecciones** y ajusta los límites del simulador para buscar combinaciones.
8. **Reportes.** Elige el tipo, aplica los filtros y exporta a PDF, Excel o CSV. Puedes generar comprobantes, directorios, reportes financieros, datos académicos y tarifas. En la pestaña de mensajes puedes preparar y copiar texto para WhatsApp. Los datos y los mensajes permanecen en el equipo hasta que decidas compartirlos.
9. **Respaldo y recuperación.** En **Configuración → Seguridad y respaldos** crea un respaldo manual o activa el respaldo periódico. Los respaldos periódicos se ejecutan mientras está abierta la aplicación. Al restaurar, Asesorias verifica el archivo, crea una copia de la base anterior y se cierra. Abre nuevamente para continuar. La contraseña local opcional protege la entrada a la interfaz. Utiliza las protecciones del sistema operativo para restringir el acceso a la carpeta de datos.

## Estructura y verificación

- `asesorias/db.py` y `asesorias/*.sql` gestionan el acceso a SQLite, las migraciones, la integridad y los respaldos.
- `rates.py`, `operations.py`, `finance.py`, `academic.py` y `analytics.py` contienen las reglas de negocio.
- `reports.py` construye los documentos y mensajes. `asesorias/ui/` contiene las ventanas y módulos Qt.
- `tests/` comprueba las reglas de precios, persistencia, cobro y restauración, además de escenarios de operación.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Las tarifas se almacenan en pesos enteros representados por centavos. Las modificaciones financieras se registran en un historial auditable. El programa arranca con la tabla oficial, las preferencias iniciales y una base vacía de alumnos y temas.
