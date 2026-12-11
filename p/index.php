<?php
/**
 * Prévias de site da Saffier: saffier.cc/p/<slug>
 *
 * Uma página só para todas as empresas. Busca a prévia no Supabase pelo slug,
 * preenche o template do ramo e registra a visita.
 * config.php é criado pelo deploy (GitHub Actions) a partir dos segredos.
 */
declare(strict_types=1);

$cfg = @include __DIR__ . '/config.php';
if (!is_array($cfg) || empty($cfg['supabase_url']) || empty($cfg['supabase_key'])) {
    http_response_code(500);
    exit('Configuração ausente.');
}

header('X-Robots-Tag: noindex, nofollow');
header('Referrer-Policy: strict-origin-when-cross-origin');

$slug = strtolower((string)($_GET['s'] ?? ''));
if (!preg_match('/^[a-z0-9-]{2,80}$/', $slug)) {
    nao_encontrada();
}

$previa = buscar_previa($slug, $cfg);
if (!$previa) {
    nao_encontrada();
}

$template = (string)$previa['template'];
if (!preg_match('#^(custom/)?[a-z0-9-]+$#', $template)) {
    nao_encontrada();
}
$arquivo = __DIR__ . '/templates/' . $template . '.html';
if (!is_file($arquivo)) {
    nao_encontrada();
}

$dados = is_array($previa['dados']) ? $previa['dados'] : (json_decode((string)$previa['dados'], true) ?: []);
$html = preencher((string)file_get_contents($arquivo), $dados);
$html = com_open_graph($html, $dados);

header('Content-Type: text/html; charset=utf-8');
header('Cache-Control: private, max-age=60');
echo $html;

// Registra a visita depois de entregar a página.
$ua = (string)($_SERVER['HTTP_USER_AGENT'] ?? '');
$robo = (bool)preg_match('/bot|crawl|spider|slurp|facebookexternalhit|whatsapp|telegram|preview|curl|wget|python|headless|saffier-check/i', $ua);
// Quem está logado no painel (cookie do painel.php) é da casa: não conta como abertura nem avisa.
if (!empty($_COOKIE['saffier_painel'])) {
    $robo = true;
}
if (function_exists('fastcgi_finish_request')) {
    fastcgi_finish_request();
}
$aberturas = registrar_visita($slug, $cfg, $robo);
if (!$robo && $aberturas === 1) {
    avisar_primeira_abertura($slug, $dados, $cfg);
}


// ------------------------------------------------------------------ funções

function rpc(string $funcao, array $corpo, array $cfg, float $timeout = 4.0): ?string
{
    $ch = curl_init(rtrim($cfg['supabase_url'], '/') . '/rest/v1/rpc/' . $funcao);
    curl_setopt_array($ch, [
        CURLOPT_POST           => true,
        CURLOPT_POSTFIELDS     => json_encode($corpo),
        CURLOPT_HTTPHEADER     => [
            'apikey: ' . $cfg['supabase_key'],
            'Content-Type: application/json',
            'Accept: application/json',
        ],
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_TIMEOUT_MS     => (int)($timeout * 1000),
        CURLOPT_CONNECTTIMEOUT_MS => 2000,
    ]);
    $resp = curl_exec($ch);
    $status = (int)curl_getinfo($ch, CURLINFO_HTTP_CODE);
    $erroCurl = curl_errno($ch);
    curl_close($ch);
    if ($resp !== false && $status >= 200 && $status < 300) {
        return (string)$resp;
    }
    // Guarda só o código do erro (sem dados sensíveis) para o diagnóstico na página 404.
    $j = is_string($resp) ? json_decode($resp, true) : null;
    $GLOBALS['diag'] = $funcao . ' http=' . $status . ' curl=' . $erroCurl
        . (is_array($j) && isset($j['code']) ? ' code=' . preg_replace('/[^A-Za-z0-9_]/', '', (string)$j['code']) : '');
    return null;
}

function buscar_previa(string $slug, array $cfg): ?array
{
    // Cache curto em disco para não consultar o banco a cada acesso.
    $cache = sys_get_temp_dir() . '/saffier_previa_' . md5($slug . $cfg['supabase_url']) . '.json';
    if (is_file($cache) && (time() - filemtime($cache)) < 300) {
        $linha = json_decode((string)file_get_contents($cache), true);
        if (is_array($linha)) {
            return $linha;
        }
    }
    $resp = rpc('get_previa', ['p_slug' => $slug], $cfg);
    if ($resp === null) {
        return null;
    }
    $linhas = json_decode($resp, true);
    $linha = (is_array($linhas) && isset($linhas[0])) ? $linhas[0] : null;
    if ($linha) {
        @file_put_contents($cache, json_encode($linha));
    }
    return $linha;
}

function registrar_visita(string $slug, array $cfg, bool $robo): int
{
    $ua = (string)($_SERVER['HTTP_USER_AGENT'] ?? '');
    $origem = (string)($_SERVER['HTTP_REFERER'] ?? '');
    $resp = rpc('registrar_visita', [
        'p_slug'      => $slug,
        'p_robo'      => $robo,
        'p_navegador' => mb_substr($ua, 0, 300),
        'p_origem'    => mb_substr($origem, 0, 300),
    ], $cfg, 3.0);
    // A função devolve quantas vezes pessoas já abriram (0 se ainda for a versão antiga).
    return $resp === null ? 0 : (int)json_decode($resp);
}

/** E-mail para o Hugo na primeira vez que uma pessoa abre a prévia. */
function avisar_primeira_abertura(string $slug, array $dados, array $cfg): void
{
    $para = (string)($cfg['aviso_email'] ?? '');
    if ($para === '') {
        return;
    }
    $nome = (string)($dados['nome'] ?? $slug);
    $link = 'https://' . ($_SERVER['HTTP_HOST'] ?? 'saffier.cc') . '/p/' . $slug;
    $linhas = [
        $nome . ' acabou de abrir a prévia do site.',
        '',
        'Prévia: ' . $link,
    ];
    if (!empty($dados['telefone'])) {
        $linhas[] = 'Contato: ' . $dados['telefone'];
    }
    if (!empty($dados['endereco'])) {
        $linhas[] = 'Endereço: ' . $dados['endereco'];
    }
    $linhas[] = 'Quando: ' . (new DateTime('now', new DateTimeZone('America/Sao_Paulo')))->format('d/m/Y H:i');
    $linhas[] = '';
    $linhas[] = 'Bom momento para entrar em contato.';

    $assunto = mb_encode_mimeheader($nome . ' abriu a prévia do site', 'UTF-8', 'B', "\r\n");
    $cabecalhos = implode("\r\n", [
        'From: ' . mb_encode_mimeheader('Prévias Saffier', 'UTF-8', 'B') . ' <' . $para . '>',
        'Content-Type: text/plain; charset=UTF-8',
        'Content-Transfer-Encoding: 8bit',
    ]);
    @mail($para, $assunto, implode("\n", $linhas), $cabecalhos);
}

/** {{chave}} vira o valor; chaves terminadas em _html ou _url entram sem escapar. */
function preencher(string $tpl, array $dados): string
{
    return (string)preg_replace_callback('/\{\{\s*(\w+)\s*\}\}/', function ($m) use ($dados) {
        $k = $m[1];
        $v = isset($dados[$k]) ? (string)$dados[$k] : '';
        if (str_ends_with($k, '_html') || str_ends_with($k, '_url')) {
            return $v;
        }
        return htmlspecialchars($v, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
    }, $tpl);
}

/** Título e foto para a pré-visualização do link no WhatsApp. */
function com_open_graph(string $html, array $dados): string
{
    if (stripos($html, 'property="og:') !== false) {
        return $html;
    }
    $e = fn($s) => htmlspecialchars((string)$s, ENT_QUOTES, 'UTF-8');
    $nome = $dados['nome'] ?? 'sua empresa';
    $tags = '<meta property="og:type" content="website">'
          . '<meta property="og:title" content="' . $e('Prévia do site: ' . $nome) . '">'
          . '<meta property="og:description" content="Um modelo de site feito pela Saffier, com o nome, os serviços e o endereço de vocês.">';
    if (!empty($dados['foto_hero_url'])) {
        $tags .= '<meta property="og:image" content="' . $e($dados['foto_hero_url']) . '">';
    }
    return preg_replace('#</head>#i', $tags . "\n</head>", $html, 1) ?? $html;
}

function nao_encontrada(): void
{
    http_response_code(404);
    header('Content-Type: text/html; charset=utf-8');
    $diag = isset($GLOBALS['diag']) ? $GLOBALS['diag'] : 'sem_linha';
    echo '<!-- diag: ' . htmlspecialchars($diag) . ' -->';
    echo '<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
       . '<meta name="robots" content="noindex"><title>Prévia não encontrada | Saffier</title>'
       . '<style>body{margin:0;min-height:100vh;display:grid;place-items:center;font-family:system-ui,sans-serif;background:#F6F5F1;color:#1F2E29;text-align:center;padding:24px}'
       . 'a{color:#1F2E29}</style></head><body><main><h1>Esta prévia não está mais disponível.</h1>'
       . '<p>Quer um site para a sua empresa? Fale com a gente em <a href="https://saffier.cc">saffier.cc</a>.</p></main></body></html>';
    exit;
}
