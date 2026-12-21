package es.project25.radar;

import java.io.*;
import java.net.URI;
import java.net.http.*;
import java.nio.ByteBuffer;
import java.nio.charset.*;
import java.nio.file.*;
import java.text.Normalizer;
import java.util.*;
import java.util.stream.Collectors;
import java.time.Duration;
import org.apache.commons.csv.*;

final class Registro {
    static final String URL = "https://datos.canarias.es/catalogos/general/dataset/46d17de9-4644-4e3f-bc07-aadfca2a2758/resource/b56bdbed-8ce8-419d-ad78-78230cf20f65/download/actividades-de-turismo-activo-inscritas-en-el-registro-general-turistico.csv";
    static final String PAGINA = "https://datos.canarias.es/catalogos/general/dataset/actividades-de-turismo-activo-inscritas-en-el-registro-general-turistico-de-canarias/resource/b56bdbed-8ce8-419d-ad78-78230cf20f65";
    static final CSVFormat CSV = CSVFormat.DEFAULT.builder().setDelimiter(';').get();

    record Candidato(String nombre, String clave, SortedSet<String> tipos, SortedSet<String> referencias) {
        String actividades() { return String.join(", ", tipos); }
        String motivo() {
            return "Registro de turismo activo. " + tipos.size() + " tipo(s) de actividad seleccionados. "
                + "Por confirmar: canales de venta, quién revisa los pagos y cuánto tarda.";
        }
    }

    static String normalizar(String s) {
        return Normalizer.normalize(s, Normalizer.Form.NFD)
                .replaceAll("\\p{M}+", "").toLowerCase(Locale.ROOT)
                .replaceAll("[^\\p{L}\\p{N}]+", " ").strip();
    }

    static String descargar(String archivo) throws IOException, InterruptedException {
        byte[] bytes;
        if (!archivo.isBlank()) {
            bytes = Files.readAllBytes(Path.of(archivo));
        } else {
            var http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(12))
                    .followRedirects(HttpClient.Redirect.NORMAL).build();
            var req = HttpRequest.newBuilder(URI.create(URL)).timeout(Duration.ofSeconds(45)).GET().build();
            var res = http.send(req, HttpResponse.BodyHandlers.ofByteArray());
            if (res.statusCode() != 200) throw new IOException("Registro HTTP " + res.statusCode());
            bytes = res.body();
        }
        if (bytes.length > 12_000_000) throw new IOException("Fuente demasiado grande");
        return StandardCharsets.UTF_8.newDecoder().decode(ByteBuffer.wrap(bytes)).toString().replaceFirst("^\uFEFF", "");
    }

    static List<Candidato> filtrar(String datos, String isla, String tipos) throws IOException {
        Set<String> objetivos = Arrays.stream(tipos.split(",")).map(Registro::normalizar)
                .filter(s -> !s.isBlank()).collect(Collectors.toSet());
        Map<String,Candidato> grupos = new TreeMap<>();
        try (var parser = CSV.builder().setHeader().setSkipHeaderRecord(true).setTrim(true).get()
                .parse(new StringReader(datos))) {
            if (!parser.getHeaderNames().containsAll(List.of("actividad_id", "actividad_tipo",
                    "actividad_nombre_comercial", "direccion_isla_nombre")))
                throw new IOException("Ha cambiado la cabecera del CSV. Revisa la fuente antes de continuar.");
            for (var r : parser) {
                if (!r.isConsistent()) throw new IOException("Fila incompleta del registro " + r.getRecordNumber());
                if (!normalizar(r.get("direccion_isla_nombre")).equals(normalizar(isla))) continue;
                String nombre = r.get("actividad_nombre_comercial").replaceAll("\\s+", " ").strip();
                String tipo = r.get("actividad_tipo");
                String clave = normalizar(nombre);
                if (clave.isEmpty() || nombre.equalsIgnoreCase("_U") || nombre.length() > 250
                        || !objetivos.contains(normalizar(tipo))) continue;
                Candidato c = grupos.computeIfAbsent(clave, k ->
                    new Candidato(nombre, k, new TreeSet<>(String.CASE_INSENSITIVE_ORDER), new TreeSet<>()));
                c.tipos().add(tipo);
                c.referencias().add(r.get("actividad_id"));
            }
        }
        if (grupos.isEmpty()) throw new IOException("Ninguna coincidencia. Comprueba isla, tipos y formato.");
        return grupos.values().stream()
                .sorted(Comparator.comparingInt((Candidato c) -> c.tipos().size()).reversed()
                .thenComparing(Candidato::clave)).toList();
    }

    static String celda(String s) {
        String clean = s.replaceAll("\\p{Cntrl}", " ").strip();
        return clean.matches("^[=+@-].*") ? "'" + clean : clean;
    }
    static void exportar(Path destino, List<Candidato> lista) throws IOException {
        try (var out = Files.newBufferedWriter(destino, StandardCharsets.UTF_8)) {
            out.write('\uFEFF');
            try (var csv = CSV.print(out)) {
                csv.printRecord("Nombre comercial","Actividades","Referencias","Por verificar","Fuente");
                for (Candidato c : lista) {
                    csv.printRecord(celda(c.nombre()), celda(c.actividades()), celda(String.join(" / ", c.referencias())),
                        c.motivo(), PAGINA);
                }
            }
        }
    }
}
