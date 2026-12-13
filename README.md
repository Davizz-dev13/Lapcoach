# Lapcoach

Analizador de vueltas para Assetto Corsa, F1 25 y F1 26. Autor: David Gallardo.
Se engancha al juego mientras corres, guarda cada vuelta y te dice en que curvas pierdes tiempo y por que.
Todo corre en tu PC. No envia nada a ningun sitio.

## Ver como es, sin juego

Abre `demo_dashboard.html` con doble clic. No necesita Python. Son vueltas simuladas de un circuito inventado.

## Pasos (Windows)

1. Instala Python 3.8 o superior desde python.org (marca "Add python to PATH"). No hace falta instalar nada mas.
2. Descomprime la carpeta `lapcoach`. Los archivos `.bat` se abren con doble clic.
3. `1_demo.bat`: dashboard en vivo con vueltas simuladas (http://127.0.0.1:8765).
4. Assetto Corsa: entra en pista y abre `2_assetto_corsa.bat`. No hay que activar nada en el juego. Da vueltas completas. Si Lapcoach arranca antes, espera a que AC abra su memoria compartida; no la crea ni escribe en ella.
5. F1 26: en el juego, Ajustes > Telemetria: UDP activado, IP `127.0.0.1`, puerto `20777`, formato 2026
   (los nombres exactos del menu pueden variar). Entra en pista y abre `3_f1_26.bat`. Da vueltas completas.
   Para F1 25: Ajustes > Ajustes de telemetria. Telemetria UDP activada, difusion UDP desactivada, IP `127.0.0.1`
   si juegas en el mismo PC, puerto `20777`, frecuencia `20 Hz` y formato `2025`. Abre `6_f1_25.bat` o ejecuta
   `python -m lapcoach live f125`. Para diagnosticar, cierra la captura y ejecuta `python -m lapcoach doctor f125`.
6. Si no pasa nada, abre `5_diagnostico.bat` con el juego en pista: dice que falla (juego no abierto, no estas en pista,
   puerto ocupado, formato UDP distinto...).
7. Cada vuelta se guarda en `C:\Users\TU_USUARIO\lapcoach_data`. `4_ver_vueltas_guardadas.bat` abre el dashboard con ellas.
   Una vuelta se guarda al cruzar meta. La primera vuelta de cada sesion se descarta (sale de boxes, esta incompleta):
   sal de boxes, cruza meta una vez (eso cierra la vuelta de salida) y sigue rodando hasta volver a cruzar meta.
   Mientras corres, la terminal avisa: descarta la vuelta de salida, muestra el progreso cada 15 segundos
   ("Grabando vuelta N...") y confirma cada vuelta guardada. Pausar el juego un momento no reinicia nada.

Linea de comandos: `python -m lapcoach live ac|f1|f125`, `demo`, `dashboard`, `doctor [ac|f1|f125]`, `export archivo.html`, `import vuelta.csv`.

## Dashboard

- Trazada de la vuelta seleccionada, dibujada desde las posiciones del coche en vista superior. Se respeta el sentido de la vuelta. El boton Girar mapa 180 grados cambia la orientacion sin volver a espejar el trazado. No es un plano oficial. T1, T2, etc. identifican zonas de analisis, no las curvas oficiales. Si faltan coordenadas utilizables no se toma el mapa de otra vuelta. Con referencia, incluso las diferencias pequenas pintan el tramo rojo (pierdes) o verde (ganas); el color es mas intenso cuanto mayor es el cambio local de tiempo. En empate o sin referencia, gris.
- Delta de tiempo acumulado, velocidad, acelerador, freno, volante y marcha por distancia, tuyo (azul) contra referencia (verde),
  con cursor sincronizado. Rueda: zoom. Arrastrar: mover. Doble clic o Esc: ver todo. Flechas: curva anterior o siguiente.
- "Donde esta el tiempo": las curvas donde mas pierdes. Panel por curva: metros de distancia a la referencia en frenada,
  giro, vertice y gas a fondo (negativo = antes que la referencia), velocidad minima y consejos.
- Vuelta teorica con dos o mas registros utilizables. No se muestran sectores oficiales porque no se guardan.

## Que es la referencia

No se inventa ninguna linea perfecta. Tres opciones:
- Vuelta teorica: une tus mejores tramos (cada curva y cada recta) de todas tus vueltas guardadas en ese circuito y coche. Son tramos que ya conduciste. Mejora cuantas mas vueltas tengas.
- Mi mejor vuelta.
- Referencia importada: `python -m lapcoach import archivo.csv` con una vuelta de otro piloto en el mismo formato CSV (mismo circuito).

La vuelta seleccionada no se compara consigo misma. Con una sola vuelta utilizable no hay diferencia; con otra vuelta utilizable se puede comparar con ella.

### Recortes y vuelta teórica

La teórica elige el mejor tramo comparable de cada curva y recta. Para apartar un posible recorte se exige que la trazada se aleje de las demás durante varias muestras, vuelva a coincidir en la entrada y la salida y acorte el recorrido de forma clara. Se contrasta con al menos otras dos vueltas con coordenadas utilizables. No se emplea una bandera de límites de pista para detectar recortes, ni se aparta un tramo solo porque sea rápido o por pisar un poco por fuera.

Se aparta solo el tramo afectado; el resto de esa vuelta puede aportar a la teórica. Si el recorte está en tu vuelta seleccionada, se marca como "No comparable" y no sale ningún consejo de conducción para la zona. El cronómetro y el CSV original no cambian. La diferencia bruta sigue incluyendo esos segundos, separados en "Dónde está el tiempo". Con muchos recortes, trazadas muy distintas o sin coordenadas suficientes, el filtro puede no detectar un atajo; el panel indica cuando falta contraste.

## Limites

- Las causas son reglas simples sobre freno, velocidad minima, gas, volante y marcha (marcha mas larga o mas corta que la referencia en el vertice). Sin video no ve la trazada real.
- Assetto Corsa: Lapcoach no lee un indicador de vuelta invalida. Si el juego no avanza el contador o no da un tiempo, la vuelta puede no aparecer. Si un CSV tiene un cronometro incoherente, la vuelta sigue visible pero no se usa para comparar. Los CSV existentes no se cambian.
- La longitud del circuito en AC se estima integrando la velocidad. Las capturas nuevas guardan la variante de AC cuando el juego la comunica. Las antiguas siguen visibles bajo "variante sin registrar"; no se mezclan con una variante identificada.
- F1 25 y F1 26: el programa no lee la seleccion de coche; guarda cada juego por separado y agrupa por circuito.
- Cada vuelta es un CSV legible (`pos, t_ms, speed, throttle, brake, steer, gear, x, y`).

## Tests

`python tests/test_all.py` (tarda un minuto: usa datos simulados).

## Como evita las falsas alarmas (v4)

Un consejo solo sale si pasa todos estos filtros:

1. **Tu variacion normal.** Por curva se mide cuanto cambias tu entre vueltas limpias (mediana y MAD x 1.4826). La diferencia con la referencia tiene que ser mayor que 2.5 veces esa variacion, mas un margen porque la referencia es el mejor de N intentos (valor esperado del maximo de N normales). Nunca un umbral fijo de "8 m".
2. **Suelo del sensor.** Una casilla del remuestreo mide unos 4.4 m en 5 km. Por debajo de 1.5 casillas o 2 km/h no se avisa.
3. **Vueltas limpias.** Se descartan invalidas, de entrada o salida de boxes, incompletas, mas lentas del 107% de la mejor y las que tienen otro neumatico o clima. Minimo 3 vueltas para medir tu variacion, 5 para confianza alta.
4. **El tiempo perdido supera el ruido.** La perdida en la curva debe ser mayor que 15 ms y 2.5 veces la variacion de tu tiempo en esa curva.
5. **Repeticion.** Cuenta en cuantas de tus ultimas 4 vueltas aparece la misma causa. Una vez suelta baja la confianza.
6. **La causa explica el tiempo.** Con t = d / v se calcula cuantos ms puede explicar una velocidad minima menor o un gas tardio. Si explica muy poco, resta confianza. Frenar antes con mas velocidad en el vertice no se marca como fallo.
7. **Una sola causa raiz.** La de mas evidencia; las demas salen como "efecto".
8. **Referencia propia.** Si la referencia sale de tus vueltas, la confianza maxima es media. Para llegar a alta, importa una vuelta de otra fuente (comando import).

Cada aviso trae confianza (alta, media, baja) y los motivos. La casilla "Solo avisos fiables" oculta los de confianza baja. Si pierdes tiempo de verdad pero ninguna metrica lo explica, lo dice y no inventa causa.
En vivo se guardan el neumatico (AC) y el clima y la temperatura de pista (F1 26) para comparar solo condiciones parecidas.

### Avisos de frenada (v5)

El punto de frenada es sintoma, no causa. Un aviso "frenas X m antes o despues" solo cuenta si el tramo de entrada (desde que empiezas a frenar hasta el vertice) pierde tiempo por encima de tu ruido en ese tramo. Si no lo pierde, es un margen y baja a confianza baja. Ademas, en cada curva la causa raiz que se muestra es la velocidad minima, el gas o lo que mas pese, y la frenada pasa a "efecto". La casilla "Frenada estricta" (activa por defecto) se puede quitar para ver el criterio anterior como comparacion.

### Revisar vueltas guardadas (v6)

Todas las vueltas completas se guardan, tambien las invalidas (marcadas, no cuentan como referencia ni para la variacion normal), cada una con su circuito, su sesion y su numero de vuelta. Arriba hay tres menus: Circuito, Sesion y Vuelta. Al cambiar de circuito, el menu de vueltas muestra las de ese circuito de todas las sesiones anteriores, y se puede abrir por ejemplo la vuelta 10 de una sesion. La mejor vuelta valida de cada circuito lleva una estrella.
El cursor esta enlazado en los dos sentidos: al pasar el raton por el circuito, las graficas de telemetria marcan ese punto, igual que al reves.


## Diagnostico causal (v7)

Cada curva se parte en entrada (inicio de frenada hasta vertice) y salida (vertice hasta el final). Se compara con la referencia fase a fase usando freno, gas, volante y velocidad. Una regla solo se activa si supera tu variacion normal (medida en tus vueltas limpias) y un suelo fijo, y la curva pierde mas que su ruido.

- Subviraje: ganas en la entrada, pierdes en la salida, con frenada tarde o fuerte, menos velocidad en el vertice o gas tardio. Sin pista de frenada: "senal insuficiente".
- Frenada prudente: pierdes en la entrada y ganas en la salida. Si el neto esta dentro del ruido no es un error.
- Curva lenta, solo salida, solo entrada: perdida en ambas fases, solo en la salida o solo en la entrada.
- Suelta brusca del freno: la caida del freno es 1,5 veces mas rapida que la referencia y hay correcciones de volante o menos velocidad minima.
- Derrape en la salida por gas: el gas sube 1,5 veces mas rapido, mas correcciones de volante en la salida y perdida de velocidad o de tiempo de salida. Sin esas pruebas: "senal insuficiente".
- Sobreviraje de entrada inducido por el freno y subviraje de salida inducido por el gas: se presentan como hipotesis, confianza maxima "media". Sin angulo de deriva ni fuerza lateral no se pueden separar de un sobreviraje o subviraje no inducido; la explicacion lo dice.
- Recta larga despues de la curva (450 m o mas): se suma lo que pierdes en la entrada y lo que ganas del vertice al final de la recta. Si el neto compensa no se avisa de la entrada lenta.
- Curvas encadenadas (hasta 350 m): si la salida de la primera es mas lenta y la siguiente pierde, se atribuye parte de la perdida a la primera (con los ms que explica esa velocidad). Si una pierde y la otra gana, se calcula el neto del par frente al ruido de las dos.

La confianza maxima con una referencia interna (tus propias vueltas) es "media"; "alta" solo con una vuelta de referencia importada. "Frenada estricta" sigue controlando los avisos de frenada.

## Ritmo habitual por curva (v18)

Pulsa una curva en el mapa de Delta. En la ficha aparecen el tiempo habitual (mediana), el mejor tiempo real y cuántas vueltas se acercaron a ese mejor tiempo. No hay un selector extra ni cambian los colores de Delta.

Se usan tus vueltas guardadas del mismo juego, coche, circuito y variante, con el mismo clima y neumático cuando ambos están registrados. Se excluyen posibles recortes solo del tramo afectado. «Cerca del mejor» significa a no más de 30 ms o el 1 % del mejor tiempo, el mayor de los dos márgenes. Se necesitan al menos tres vueltas comparables por curva; algunos CSV antiguos pueden no tener geometría suficiente. La ficha no cambia tus grabaciones.
