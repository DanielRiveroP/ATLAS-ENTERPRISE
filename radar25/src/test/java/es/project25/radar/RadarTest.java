package es.project25.radar;

import java.io.IOException;
import java.util.*;
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

class RadarTest {
    private static final String MUESTRA = """
            actividad_id;actividad_tipo;actividad_nombre_comercial;direccion_isla_nombre;longitud;latitud
            12;Kayak;Mar Azul;Tenerife;;
            13;Snorkel;Mar Ázul;Tenerife;;
            14;Buceo;"Centro; Norte";TENERIFE;;
            15;Buceo;Centro Sur;Gran Canaria;;
            16;Surf;Otro;Tenerife;;
            17;Buceo;_U;Tenerife;;
            """;

    @Test void filtraAgrupaYOrdena() throws Exception {
        var lista = Registro.filtrar("\uFEFF" + MUESTRA, "Tenerife", "Buceo,Kayak,Snorkel");
        assertEquals(2, lista.size());
        assertEquals("mar azul", lista.get(0).clave());
        assertEquals(2,lista.get(0).referencias().size());
        assertEquals("Centro; Norte",lista.get(1).nombre());
        assertEquals("'=7+3",Registro.celda(" =7+3"));
    }

    @Test void rechazaFuenteIncorrecta() {
        assertThrows(IOException.class, () -> Registro.filtrar("correo,cliente\nx,y","Tenerife","Buceo"));
        assertThrows(IOException.class, () -> Registro.filtrar(MUESTRA,"El Hierro","Buceo"));
    }

}
