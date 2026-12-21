<?php
// Check-up do site: recebe ?site=dominio e devolve JSON com quatro testes.
// Com &parte=velocidade devolve só o teste de velocidade, que demora mais e usa a chave
// do PageSpeed Insights guardada em checkup-config.php (nunca aparece na página).
// Só lê informação pública. Não usa banco de dados.
declare(strict_types=1);
header('Content-Type: application/json; charset=utf-8');
header('Cache-Control: no-store');
header('X-Robots-Tag: noindex');
header('X-Content-Type-Options: nosniff');

if (($_GET['parte'] ?? '') === 'ip') { echo json_encode(array_intersect_key($_SERVER, array_flip(['REMOTE_ADDR', 'HTTP_X_FORWARDED_FOR', 'HTTP_X_REAL_IP', 'HTTP_CDN_REAL_IP', 'HTTP_CF_CONNECTING_IP', 'HTTP_TRUE_CLIENT_IP'])) + ['tmp' => sys_get_temp_dir()]); exit; } // diagnóstico temporário
const LIMITE_HORA = 12;      // testes novos por pessoa, por hora
const LIMITE_GERAL = 400;    // testes novos no total, por hora
const CACHE_SEG = 21600;     // o mesmo site volta do cache por 6 horas

function sair(int $http, array $d): never {
    http_response_code($http);
    echo json_encode($d, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_INVALID_UTF8_SUBSTITUTE);
    exit;
}

/** Endereço digitado -> domínio limpo, ou null. */
function dominio(string $t): ?string {
    $t = trim($t);
    if ($t === '' || strlen($t) > 300) return null;
    if (!preg_match('~^https?://~i', $t)) $t = 'http://' . $t;
    $p = parse_url($t);
    if (!$p || empty($p['host']) || isset($p['user']) || isset($p['port'])) return null;
    $h = rtrim(mb_strtolower($p['host'], 'UTF-8'), '.');
    if (function_exists('idn_to_ascii') && preg_match('/[^\x20-\x7e]/', $h)) $h = (string)idn_to_ascii($h);
    if (strlen($h) > 253 || !preg_match('/^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9]$/', $h)) return null;
    return $h;
}

/** Só aceita IP público: o servidor nunca pode ser usado para abrir rede interna. */
function ipPublico(string $h): ?string {
    static $guarda = [];
    if (array_key_exists($h, $guarda)) return $guarda[$h];
    $ips = gethostbynamel($h) ?: [];
    if (!$ips) { usleep(300000); $ips = gethostbynamel($h) ?: []; }
    foreach ($ips as $ip) {
        if (!filter_var($ip, FILTER_VALIDATE_IP, FILTER_FLAG_IPV4 | FILTER_FLAG_NO_PRIV_RANGE | FILTER_FLAG_NO_RES_RANGE)) return $guarda[$h] = null;
        $n = ip2long($ip);
        foreach ([['100.64.0.0', 10], ['192.0.0.0', 24], ['198.18.0.0', 15], ['224.0.0.0', 4]] as [$r, $b])
            if (($n >> (32 - $b)) === (ip2long($r) >> (32 - $b))) return $guarda[$h] = null;
    }
    return $guarda[$h] = $ips[0] ?? null;
}

/** Um pedido, sem seguir redirecionamento. Falha de rede ganha uma segunda chance. */
function pedir(string $url, int $max = 1500000, int $tempo = 8): array {
    $r = pedirUma($url, $max, $tempo);
    return $r['rede'] ? pedirUma($url, $max, $tempo) : $r;
}

function pedirUma(string $url, int $max, int $tempo): array {
    $r = ['ok' => false, 'ssl' => false, 'rede' => false, 'http' => 0, 'cab' => [], 'corpo' => '', 'url' => $url];
    $p = parse_url($url);
    $esq = strtolower($p['scheme'] ?? '');
    $h = dominio($p['host'] ?? '');
    if (!$h || !in_array($esq, ['http', 'https'], true) || isset($p['port']) || isset($p['user'])) return $r;
    if (!$ip = ipPublico($h)) return $r;
    $c = curl_init($url);
    curl_setopt_array($c, [
        CURLOPT_RESOLVE => ["$h:" . ($esq === 'https' ? 443 : 80) . ":$ip"],
        CURLOPT_PROTOCOLS => CURLPROTO_HTTP | CURLPROTO_HTTPS, CURLOPT_FOLLOWLOCATION => false, CURLOPT_PROXY => '',
        CURLOPT_CONNECTTIMEOUT => 6, CURLOPT_TIMEOUT => $tempo, CURLOPT_ENCODING => '',
        CURLOPT_USERAGENT => 'Mozilla/5.0 (compatible; SaffierCheckup/1.0; +https://saffier.cc)',
        CURLOPT_HTTPHEADER => ['Accept: text/html,application/xhtml+xml,application/json,image/*;q=0.9,*/*;q=0.8', 'Accept-Language: pt-BR,pt;q=0.9'],
        CURLOPT_HEADERFUNCTION => function ($c, $l) use (&$r) {
            if (preg_match('/^([\w-]+):\s*(.*)$/', trim($l), $m)) {
                $k = strtolower($m[1]);
                $r['cab'][$k] = isset($r['cab'][$k]) ? $r['cab'][$k] . ', ' . $m[2] : $m[2];
            }
            return strlen($l);
        },
        CURLOPT_WRITEFUNCTION => function ($c, $d) use (&$r, $max) {
            $r['corpo'] .= $d;
            return strlen($r['corpo']) > $max ? 0 : strlen($d);
        },
    ]);
    curl_exec($c);
    $e = curl_errno($c);
    $r['http'] = (int)curl_getinfo($c, CURLINFO_RESPONSE_CODE);
    $r['ssl'] = in_array($e, [35, 51, 58, 59, 60, 77, 83], true);
    $r['ok'] = $r['http'] > 0 && ($e === 0 || $e === 23);
    $r['rede'] = !$r['ok'] && in_array($e, [7, 16, 28, 52, 55, 56, 92], true);
    curl_close($c);
    return $r;
}

function juntar(string $base, string $u): string {
    $u = trim($u);
    if (preg_match('~^https?://~i', $u)) return $u;
    $p = parse_url($base);
    if (str_starts_with($u, '//')) return $p['scheme'] . ':' . $u;
    $raiz = $p['scheme'] . '://' . $p['host'];
    if (str_starts_with($u, '/')) return $raiz . $u;
    return $raiz . preg_replace('~[^/]*$~', '', $p['path'] ?? '/') . $u;
}

/** Segue até cinco redirecionamentos, conferindo o destino de cada um. */
function abrir(string $url, int $max = 1500000): array {
    for ($i = 0; $i < 6; $i++) {
        $r = pedir($url, $max);
        if (!$r['ok'] || $r['http'] < 300 || $r['http'] > 399 || empty($r['cab']['location'])) return $r;
        $url = juntar($url, $r['cab']['location']);
    }
    return $r;
}

/** Lista de respostas, ou null quando a consulta falhou (diferente de "não existe"). */
function dns(string $n, string $t): ?array {
    $r = pedir('https://dns.google/resolve?name=' . rawurlencode($n) . '&type=' . $t, 400000);
    $j = json_decode($r['corpo'], true) ?: [];
    if ($r['http'] !== 200 || !in_array($j['Status'] ?? -1, [0, 3], true)) return null;
    $cod = ['TXT' => 16, 'MX' => 15][$t];
    $o = [];
    foreach ($j['Answer'] ?? [] as $a) if (($a['type'] ?? 0) === $cod) $o[] = str_replace(['" "', '"'], '', $a['data']);
    return $o;
}

/** Domínio registrado (sem "www", "loja"...), vencimento e se o registro respondeu. */
function registro(string $h): array {
    $p = explode('.', $h);
    $rdap = end($p) === 'br' ? 'https://rdap.registro.br/domain/' : 'https://rdap.org/domain/';
    for ($n = 2; $n <= min(4, count($p)); $n++) {
        $d = implode('.', array_slice($p, -$n));
        $r = abrir($rdap . $d, 400000);
        $j = json_decode($r['corpo'], true) ?: [];
        if ($r['http'] === 200) {
            foreach ($j['events'] ?? [] as $e) if (($e['eventAction'] ?? '') === 'expiration') return [$d, substr($e['eventDate'], 0, 10), true];
            // "com.br" e parecidos existem, mas não são o domínio da empresa
            if (end($p) !== 'br' || $n === count($p)) return [$d, null, true];
        } elseif ($r['http'] !== 404 && $r['http'] !== 400) break;
    }
    // Sem resposta do registro: com.br e parecidos têm três partes
    $tres = count($p) > 2 && strlen(end($p)) === 2 && strlen($p[count($p) - 2]) <= 3;
    return [implode('.', array_slice($p, $tres ? -3 : -2)), null, false];
}

function metas(string $html, string $tipo): array {
    if ($html === '') return [];
    if (preg_match('/charset=["\']?\s*(iso-8859-1|windows-1252)/i', $tipo . substr($html, 0, 3000))) $html = mb_convert_encoding($html, 'UTF-8', 'Windows-1252');
    $d = new DOMDocument();
    @$d->loadHTML('<?xml encoding="UTF-8">' . $html, LIBXML_NOERROR | LIBXML_NOWARNING | LIBXML_NONET);
    $o = [];
    foreach ($d->getElementsByTagName('meta') as $m) {
        $k = strtolower($m->getAttribute('property') ?: $m->getAttribute('name'));
        if ($k && !isset($o[$k]) && trim($m->getAttribute('content')) !== '') $o[$k] = trim($m->getAttribute('content'));
    }
    $t = $d->getElementsByTagName('title')->item(0);
    if ($t) $o['title'] = trim((string)preg_replace('/\s+/u', ' ', $t->textContent));
    return $o;
}

/** Conta os testes por pessoa e no total, por hora. */
function limitar(string $dir, string $tipo): void {
    foreach ([["p$tipo-" . sha1($_SERVER['REMOTE_ADDR'] ?? ''), LIMITE_HORA], ["geral$tipo", LIMITE_GERAL]] as [$quem, $max]) {
        $f = @fopen("$dir/l-$quem-" . date('YmdH'), 'c+');
        if (!$f) sair(503, ['erro' => 'O check-up está indisponível no momento.']);
        flock($f, LOCK_EX);
        $n = (int)stream_get_contents($f);
        if ($n >= $max) sair(429, ['erro' => 'Muitos testes na última hora. Tente de novo mais tarde.']);
        ftruncate($f, 0); rewind($f); fwrite($f, (string)($n + 1)); fclose($f);
    }
}

/** Resultado do Lighthouse, medido pelo Google. null = não deu para medir. */
function medir(string $url): ?array {
    if (function_exists('medirLocal')) return medirLocal($url);   // só no ambiente de teste
    $q = http_build_query(['url' => $url, 'strategy' => 'mobile', 'category' => 'performance', 'locale' => 'pt-BR', 'key' => chave()]);
    $r = pedirUma("https://www.googleapis.com/pagespeedonline/v5/runPagespeed?$q", 12000000, 80);
    if ($r['http'] !== 200) error_log('checkup velocidade: http ' . $r['http']);
    return $r['http'] === 200 ? (json_decode($r['corpo'], true)['lighthouseResult'] ?? null) : null;
}

function chave(): string {
    $f = __DIR__ . '/checkup-config.php';
    $c = is_file($f) ? include $f : [];
    return is_array($c) ? trim((string)($c['pagespeed_key'] ?? '')) : '';
}

/** Traduz o resultado do Lighthouse para um item do laudo. */
function velocidade(?array $l): array {
    $base = ['id' => 'velocidade', 'nome' => 'Velocidade'];
    $p = $l['categories']['performance']['score'] ?? null;
    $au = $l['audits'] ?? [];
    if ($p === null || !empty($l['runtimeError']['code'])) return $base + ['estado' => 'info', 'valor' => 'Não avaliado', 'achado' => 'Não foi possível medir a velocidade agora.', 'acao' => 'Repetir o teste mais tarde.'];
    $nota = (int)round($p * 100);
    $seg = fn($k) => isset($au[$k]['numericValue']) ? str_replace('.', ',', (string)round($au[$k]['numericValue'] / 1000, 1)) . ' s' : '-';
    // problema => [auditorias do Lighthouse novo e antigo, o que fazer]
    $prob = [
        [['image-delivery-insight', 'uses-optimized-images', 'modern-image-formats', 'uses-responsive-images', 'offscreen-images'], 'Reduzir o peso das imagens', 'bytes'],
        [['document-latency-insight', 'server-response-time'], 'Melhorar o tempo de resposta da hospedagem', 'ms'],
        [['render-blocking-insight', 'render-blocking-resources'], 'Adiar arquivos que atrasam a abertura', 'ms'],
        [['unused-javascript', 'unused-css-rules'], 'Remover códigos que a página não usa', 'bytes'],
        [['third-parties-insight', 'third-party-summary', 'bootup-time'], 'Rever ferramentas de terceiros (chat, rastreadores)', 'ms'],
        [['cache-insight', 'uses-long-cache-ttl'], 'Guardar arquivos no navegador de quem volta', 'bytes'],
    ];
    $acha = [];
    foreach ($prob as [$ids, $faz, $un]) {
        $peso = 0;
        foreach ($ids as $id) {
            $x = $au[$id] ?? null;
            if (!$x || ($x['score'] ?? 1) === null || ($x['score'] ?? 1) >= 0.9) continue;
            $ganho = max(0.0, (float)($x['details']['overallSavingsMs'] ?? 0), ...array_map('floatval', array_values($x['metricSavings'] ?? [])));
            $bytes = (float)($x['details']['overallSavingsBytes'] ?? $x['details']['debugData']['wastedBytes'] ?? ($un === 'bytes' ? $x['numericValue'] ?? 0 : 0));
            $peso = max($peso, $ganho + $bytes / 2000);
        }
        if ($peso >= 50) $acha[$faz] = $peso;
    }
    arsort($acha);
    $top = array_slice(array_keys($acha), 0, 2);
    $peso = $au['total-byte-weight']['numericValue'] ?? 0;
    return $base + ['estado' => $nota >= 90 ? 'ok' : ($nota >= 50 ? 'atencao' : 'corrigir'), 'valor' => "Nota $nota de 100",
        'achado' => 'No celular, o conteúdo principal aparece em ' . $seg('largest-contentful-paint') . '.',
        'acao' => $top ? $top[0] . (isset($top[1]) ? ' e ' . mb_strtolower(mb_substr($top[1], 0, 1)) . mb_substr($top[1], 1) : '') . '.' : 'Revisar imagens, códigos e hospedagem.',
        'medidas' => [['t' => 'Primeiro conteúdo na tela', 'v' => $seg('first-contentful-paint')], ['t' => 'Conteúdo principal na tela', 'v' => $seg('largest-contentful-paint')],
            ['t' => 'Tempo travado, sem responder ao toque', 'v' => $seg('total-blocking-time')], ['t' => 'Peso da página', 'v' => $peso ? str_replace('.', ',', (string)round($peso / 1048576, 1)) . ' MB' : '-']]];
}

// ------------------------------------------------------------ entrada e limites
$h = dominio((string)(is_string($_GET['site'] ?? null) ? $_GET['site'] : ''));
if (!$h) sair(400, ['erro' => 'Confira o endereço. Exemplo: suaempresa.com.br']);

$dir = sys_get_temp_dir() . '/saffier-checkup';
if (!is_dir($dir)) @mkdir($dir, 0700, true);
if (random_int(1, 50) === 1) foreach (glob("$dir/*") ?: [] as $f) if (filemtime($f) < time() - 86400) @unlink($f);
if (($_GET['parte'] ?? '') === 'velocidade') {
    if (chave() === '' && !function_exists('medirLocal')) sair(501, ['erro' => 'Teste de velocidade ainda não configurado.']);
    $cache = "$dir/v-" . sha1($h) . '.json';
    if (is_file($cache) && filemtime($cache) > time() - CACHE_SEG) { readfile($cache); exit; }
    limitar($dir, '-v');
    if (!ipPublico($h)) sair(422, ['erro' => 'Não conseguimos abrir esse site.']);
    @set_time_limit(120);
    $i = velocidade(medir("https://$h/"));
    if ($i['estado'] !== 'info') @file_put_contents($cache, json_encode($i, JSON_UNESCAPED_UNICODE), LOCK_EX);
    sair(200, $i);
}
$cache = "$dir/c-" . sha1($h) . '.json';
if (is_file($cache) && filemtime($cache) > time() - CACHE_SEG) { readfile($cache); exit; }

limitar($dir, '');

// ------------------------------------------------------------ leitura do site
$s = abrir("https://$h/");
if (!$s['ok'] && !str_starts_with($h, 'www.') && ipPublico("www.$h")) {
    $w = abrir("https://www.$h/");
    if ($w['ok']) $s = $w;
}
$https = $s['ok'] && str_starts_with(strtolower($s['url']), 'https:');
$real = parse_url($s['url'], PHP_URL_HOST) ?: $h;
$certRuim = !$s['ok'] && $s['ssl'];
if (!$s['ok']) $s = abrir("http://$h/");
if (!$s['ok'] && !$certRuim) sair(422, ['erro' => 'Não conseguimos abrir esse site. Confira se o endereço está certo e se o site está no ar.']);
$claro = pedir("http://$real/", 200000);
$leu = $s['ok'] && $s['http'] >= 200 && $s['http'] < 300;
$c = $s['cab'];
$bloqueado = $certRuim ? 'O site não abre por causa do certificado de segurança.' : 'O site bloqueou a nossa leitura automática.';
$itens = [];

// ------------------------------------------------------------ 1. segurança
$csp = strtolower($c['content-security-policy'] ?? '');
$ld = strtolower($claro['cab']['location'] ?? '');
$script = preg_match('/(?:^|[;,])\s*script-src\s([^;]*)/', $csp, $m) || preg_match('/(?:^|[;,])\s*default-src\s([^;]*)/', $csp, $m) ? $m[1] : '';
$hsts = preg_match('/max-age\s*=\s*"?(\d+)/i', $c['strict-transport-security'] ?? '', $m) ? (int)$m[1] : 0;
$prot = [
    ['Conexão segura (cadeado)', $https],
    ['Acesso antigo é levado para a conexão segura', $https && (str_starts_with($ld, 'https:') || !$claro['ok'])],
    ['Conexão segura obrigatória no navegador', $https && $hsts >= 15768000],
    ['Site não pode ser exibido dentro de outro', (bool)preg_match('/deny|sameorigin/i', $c['x-frame-options'] ?? '') || str_contains($csp, 'frame-ancestors')],
    ['Tipos de arquivo protegidos', str_contains(strtolower($c['x-content-type-options'] ?? ''), 'nosniff')],
    ['Controle dos códigos que podem rodar', $script !== '' && (!str_contains($script, "'unsafe-inline'") || preg_match("/'(nonce|sha\d+)-/", $script))],
];
$n = count(array_filter($prot, fn($p) => $p[1]));
$nota = $https ? ([6 => 'A', 5 => 'B', 4 => 'C', 3 => 'D'][$n] ?? 'E') : 'E';
if (!$leu && !$certRuim) $itens[] = ['id' => 'seguranca', 'nome' => 'Segurança', 'estado' => 'info', 'valor' => 'Não avaliado', 'achado' => $bloqueado, 'acao' => ''];
else $itens[] = ['id' => 'seguranca', 'nome' => 'Segurança', 'estado' => $https && $n >= 5 ? 'ok' : ($https && $n >= 3 ? 'atencao' : 'corrigir'), 'valor' => "Nota $nota",
    'achado' => $https ? "$n de 6 proteções ativas." : 'O site não abre com uma conexão segura válida.',
    'acao' => $https ? 'Ativar as proteções que faltam na configuração da hospedagem.' : 'Instalar ou renovar o certificado de segurança.',
    'lista' => $leu ? array_map(fn($p) => ['t' => $p[0], 'ok' => (bool)$p[1]], $prot) : []];

// ------------------------------------------------------------ 2. domínio
[$reg, $venc, $respondeu] = registro($h);
if ($venc) {
    $dias = (int)floor((strtotime($venc) - time()) / 86400);
    $br = date('d/m/Y', strtotime($venc));
    $itens[] = ['id' => 'dominio', 'nome' => 'Domínio', 'estado' => $dias < 30 ? 'corrigir' : ($dias <= 120 ? 'atencao' : 'ok'),
        'valor' => $dias < 0 ? "Venceu em $br" : "Vence em $br",
        'achado' => $dias < 0 ? "O registro de $reg está vencido." : "Faltam $dias " . ($dias === 1 ? 'dia' : 'dias') . " para renovar $reg.",
        'acao' => $dias < 30 ? 'Renovar agora. Sem o domínio, o site e o e-mail param.' : 'Conferir se a renovação automática está ligada.'];
} else $itens[] = ['id' => 'dominio', 'nome' => 'Domínio', 'estado' => 'info', 'valor' => 'Não avaliado', 'achado' => $respondeu ? "O registro de $reg não informa a data de vencimento." : 'O registro do domínio não respondeu agora.', 'acao' => 'Conferir a data no painel onde o domínio foi comprado.'];

// ------------------------------------------------------------ 3. e-mail
$mx = dns($reg, 'MX'); $txt = dns($reg, 'TXT'); $dm = dns("_dmarc.$reg", 'TXT');
if ($mx === null || $txt === null || $dm === null) $itens[] = ['id' => 'email', 'nome' => 'E-mail', 'estado' => 'info', 'valor' => 'Não avaliado', 'achado' => 'A consulta não respondeu agora.', 'acao' => 'Repetir o teste mais tarde.'];
else {
    $temMx = (bool)array_filter($mx, fn($x) => !preg_match('/^\d*\s*\.$/', trim($x)));
    $spf = (bool)array_filter($txt, fn($x) => stripos($x, 'v=spf1') === 0);
    $d = array_values(array_filter($dm, fn($x) => stripos($x, 'v=DMARC1') === 0));
    $pol = $d && preg_match('/;\s*p\s*=\s*(\w+)/i', $d[0], $m) ? strtolower($m[1]) : '';
    $firme = in_array($pol, ['quarantine', 'reject'], true);
    if (!$temMx && !$spf && $pol === '') $itens[] = ['id' => 'email', 'nome' => 'E-mail', 'estado' => 'info', 'valor' => 'Sem e-mail', 'achado' => "$reg não está configurado para receber e-mail.", 'acao' => 'Um e-mail com o nome da empresa passa mais confiança.'];
    else {
        $bom = $spf && $firme;
        $itens[] = ['id' => 'email', 'nome' => 'E-mail', 'estado' => $bom ? 'ok' : ($spf && $pol !== '' ? 'atencao' : 'corrigir'),
            'valor' => $bom ? 'Protegido' : ($spf && $pol !== '' ? 'Proteção parcial' : 'Proteção incompleta'),
            'achado' => $bom ? 'O domínio orienta a barrar e-mails falsos em nome da empresa.' : ($spf && $pol !== '' ? 'E-mails falsos em nome da empresa são observados, mas não barrados.' : 'Faltam configurações contra e-mails falsos. O e-mail verdadeiro também pode cair no spam.'),
            'acao' => $spf && $pol !== '' ? 'Listar quem envia e-mail pela empresa e passar a barrar o restante.' : 'Publicar as configurações que faltam no painel do domínio.',
            'lista' => [['t' => 'Lista de quem pode enviar pela empresa (SPF)', 'ok' => $spf], ['t' => 'Regra contra e-mail falso publicada (DMARC)', 'ok' => $pol !== ''], ['t' => 'E-mail falso é barrado', 'ok' => $firme]]];
    }
}

// ------------------------------------------------------------ 4. link no WhatsApp
if (!$leu) $itens[] = ['id' => 'whatsapp', 'nome' => 'Link no WhatsApp', 'estado' => 'info', 'valor' => 'Não avaliado', 'achado' => $bloqueado, 'acao' => ''];
else {
    $m = metas($s['corpo'], $c['content-type'] ?? '');
    $tit = $m['og:title'] ?? $m['title'] ?? '';
    $desc = $m['og:description'] ?? $m['description'] ?? '';
    $img = $m['og:image'] ?? $m['og:image:secure_url'] ?? $m['og:image:url'] ?? '';
    $tem = false; $quebrada = false;
    if ($img !== '') {
        $img = juntar($s['url'], $img);
        $i = abrir($img, 3000000);
        $foto = str_starts_with(strtolower($i['cab']['content-type'] ?? ''), 'image/');
        $quebrada = in_array($i['http'], [404, 410], true) || ($i['http'] === 200 && !$foto);
        $tem = !$quebrada;   // se não deu para conferir, não acusa
        $mostra = $i['http'] === 200 && $foto;
    }
    $tudo = $tem && $tit !== '' && $desc !== '';
    $itens[] = ['id' => 'whatsapp', 'nome' => 'Link no WhatsApp', 'estado' => $tudo ? 'ok' : ($tem && $tit !== '' ? 'atencao' : 'corrigir'), 'valor' => $tudo ? 'Completo' : 'Incompleto',
        'achado' => $tudo ? 'O site define imagem, título e texto para o link.' : ($tem ? 'Falta o título ou o texto do link.' : ($img !== '' ? 'A imagem definida para o link não abre.' : 'O site não define uma imagem para o link.')),
        'acao' => 'Definir imagem, título e texto de compartilhamento.',
        'previa' => ['titulo' => mb_substr($tit, 0, 90), 'texto' => mb_substr($desc, 0, 160), 'imagem' => $tem && $mostra && str_starts_with($img, 'https:') ? $img : '', 'site' => $real]];
}

$out = ['site' => $h, 'data' => gmdate('c'), 'itens' => $itens];
if ($respondeu && $mx !== null && $txt !== null && $dm !== null) @file_put_contents($cache, json_encode($out, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_INVALID_UTF8_SUBSTITUTE), LOCK_EX);
sair(200, $out);
