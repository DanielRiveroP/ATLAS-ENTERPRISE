package es.project25.radar;

import java.nio.file.*;
import java.util.*;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.core.env.Environment;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.scheduling.annotation.Scheduled;

@SpringBootApplication
@EnableScheduling
public class Radar25 {
    private final Environment env;
    public Radar25(Environment env) { this.env = env; }

    public static void main(String[] args) throws Exception {
        var ctx = SpringApplication.run(Radar25.class, args);
        if (!ctx.getEnvironment().getProperty("radar.watch",Boolean.class,false)) {
            try (ctx) { ctx.getBean(Radar25.class).ejecutar(); }
        } else {
            System.out.println("En espera. Hora de Canarias. Ctrl+C para terminar.");
        }
    }

    @Scheduled(cron = "${radar.cron}", zone = "Atlantic/Canary")
    public void semanal() throws Exception {
        if (env.getProperty("radar.watch",Boolean.class,false)) ejecutar();
    }

    private String config(String nombre) { return env.getRequiredProperty("radar." + nombre); }

    synchronized void ejecutar() throws Exception {
        String entrada = config("input");
        Path salida = Path.of(config("output")).toAbsolutePath().normalize();
        if (!salida.toString().endsWith(".csv") || (!entrada.isBlank() &&
            salida.equals(Path.of(entrada).toAbsolutePath().normalize())))
            throw new IllegalArgumentException("Selecciona otra ruta .csv para la salida.");
        var lista = Registro.filtrar(Registro.descargar(entrada), config("island"),config("types"));
        System.out.println("Candidatos tras agrupar nombres similares: " + lista.size());
        Registro.exportar(salida,lista);
        System.out.println("CSV para ATLAS creado en " + salida);
    }
}
