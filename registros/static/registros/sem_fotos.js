// Retira as fotos de um .xlsx antes do envio (não são importadas e passam do limite de 4,5 MB da hospedagem).
// O .xlsx é um zip: as entradas são copiadas como estão; cada arquivo de xl/media vira um PNG de 1 pixel.
(function (global) {
    const PIXEL = Uint8Array.from(atob(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="),
        c => c.charCodeAt(0));

    function crc32(bytes) {
        let c = 0xffffffff;
        for (const b of bytes) {
            c ^= b;
            for (let k = 0; k < 8; k++) c = c & 1 ? (c >>> 1) ^ 0xedb88320 : c >>> 1;
        }
        return (c ^ 0xffffffff) >>> 0;
    }

    function reescrever(buffer) {
        const v = new DataView(buffer), u = new Uint8Array(buffer), texto = new TextDecoder();
        let fim = u.length - 22;
        while (fim >= 0 && v.getUint32(fim, true) !== 0x06054b50) fim--;
        if (fim < 0) return null;
        const total = v.getUint16(fim + 10, true);
        let pos = v.getUint32(fim + 16, true), escrito = 0, trocou = false;
        const partes = [], indice = [];
        for (let i = 0; i < total; i++) {
            const tamNome = v.getUint16(pos + 28, true);
            const tamCentral = 46 + tamNome + v.getUint16(pos + 30, true) + v.getUint16(pos + 32, true);
            const nomeBytes = u.subarray(pos + 46, pos + 46 + tamNome);
            const nome = texto.decode(nomeBytes);
            const local = v.getUint32(pos + 42, true);
            const inicio = local + 30 + v.getUint16(local + 26, true) + v.getUint16(local + 28, true);
            let dados = u.subarray(inicio, inicio + v.getUint32(pos + 20, true));
            let metodo = v.getUint16(pos + 10, true), crc = v.getUint32(pos + 16, true);
            let original = v.getUint32(pos + 24, true);
            if (nome.startsWith("xl/media/")) {
                dados = PIXEL; metodo = 0; crc = crc32(PIXEL); original = PIXEL.length; trocou = true;
            }
            const marcas = v.getUint16(pos + 8, true) & 0x0800;  // nome em UTF-8
            const cab = new DataView(new ArrayBuffer(30));
            cab.setUint32(0, 0x04034b50, true); cab.setUint16(4, 20, true);
            cab.setUint16(6, marcas, true); cab.setUint16(8, metodo, true);
            cab.setUint32(10, v.getUint32(pos + 12, true), true); cab.setUint32(14, crc, true);
            cab.setUint32(18, dados.length, true); cab.setUint32(22, original, true); cab.setUint16(26, tamNome, true);
            const central = new Uint8Array(46 + tamNome), cv = new DataView(central.buffer);
            central.set(u.subarray(pos, pos + 46)); central.set(nomeBytes, 46);
            cv.setUint16(8, marcas, true); cv.setUint16(10, metodo, true); cv.setUint32(16, crc, true);
            cv.setUint32(20, dados.length, true); cv.setUint32(24, original, true);
            cv.setUint16(30, 0, true); cv.setUint16(32, 0, true); cv.setUint32(42, escrito, true);
            partes.push(new Uint8Array(cab.buffer), nomeBytes, dados);
            indice.push(central);
            escrito += 30 + tamNome + dados.length;
            pos += tamCentral;
        }
        if (!trocou) return null;
        const tamIndice = indice.reduce((s, c) => s + c.length, 0);
        const rodape = new DataView(new ArrayBuffer(22));
        rodape.setUint32(0, 0x06054b50, true); rodape.setUint16(8, total, true); rodape.setUint16(10, total, true);
        rodape.setUint32(12, tamIndice, true); rodape.setUint32(16, escrito, true);
        return new Blob([...partes, ...indice, new Uint8Array(rodape.buffer)]);
    }

    // Só mexe no arquivo grande; qualquer problema devolve o original (o servidor valida).
    global.semFotos = async function (arquivo, limite = 3.5 * 1024 * 1024) {
        if (arquivo.size <= limite) return arquivo;
        try {
            return reescrever(await arquivo.arrayBuffer()) || arquivo;
        } catch (_) {
            return arquivo;
        }
    };
})(globalThis);
