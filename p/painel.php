<?php
/**
 * Painel de envios da prospecção: saffier.cc/p/painel.php
 *
 * Mostra para quem o e-mail foi enviado e quem abriu a prévia.
 * A senha fica só no Supabase (hash bcrypt); aqui guardamos apenas um token de sessão
 * num cookie. Ver supabase/003_painel.sql.
 */
declare(strict_types=1);

$cfg = @include __DIR__ . '/config.php';
if (!is_array($cfg) || empty($cfg['supabase_url']) || empty($cfg['supabase_key'])) {
    http_response_code(500);
    exit('Configuração ausente.');
}

header('X-Robots-Tag: noindex, nofollow');
header('Referrer-Policy: no-referrer');
header('X-Frame-Options: DENY');
header('Cache-Control: no-store');
header('Content-Type: text/html; charset=utf-8');

const COOKIE = 'saffier_painel';
$token = (string)($_COOKIE[COOKIE] ?? '');
$erro = '';

if ($_SERVER['REQUEST_METHOD'] === 'POST') {
    $acao = (string)($_POST['acao'] ?? '');
    if ($acao === 'entrar') {
        $novo = json_decode((string)painel_rpc('painel_entrar', ['p_senha' => (string)($_POST['senha'] ?? '')], $cfg), true);
        if (is_string($novo) && $novo !== '') {
            definir_cookie($novo, time() + 12 * 3600);
            redirecionar();
        }
        usleep(800000);
        $erro = 'Senha incorreta (ou muitas tentativas: espere 15 minutos).';
    } elseif ($acao === 'sair' && $token !== '') {
        painel_rpc('painel_sair', ['p_token' => $token], $cfg);
        definir_cookie('', time() - 3600);
        redirecionar();
    }
}

$linhas = null;
if ($token !== '') {
    $resp = painel_rpc('painel_envios', ['p_token' => $token], $cfg, 15.0);
    $linhas = $resp === null ? null : json_decode($resp, true);
    if (!is_array($linhas)) {
        $linhas = null;
        if ($resp !== null) {
            // Token vencido ou inválido: volta para o login.
            definir_cookie('', time() - 3600);
        } else {
            $erro = 'Não consegui falar com o banco agora. Tente de novo em instantes.';
        }
    }
}

if ($linhas === null) {
    tela_login($erro);
    exit;
}
tela_painel($linhas);


// ------------------------------------------------------------------ funções

function painel_rpc(string $funcao, array $corpo, array $cfg, float $timeout = 6.0): ?string
{
    $ch = curl_init(rtrim($cfg['supabase_url'], '/') . '/rest/v1/rpc/' . $funcao);
    curl_setopt_array($ch, [
        CURLOPT_POST              => true,
        CURLOPT_POSTFIELDS        => json_encode($corpo),
        CURLOPT_HTTPHEADER        => [
            'apikey: ' . $cfg['supabase_key'],
            'Content-Type: application/json',
            'Accept: application/json',
        ],
        CURLOPT_RETURNTRANSFER    => true,
        CURLOPT_TIMEOUT_MS        => (int)($timeout * 1000),
        CURLOPT_CONNECTTIMEOUT_MS => 3000,
    ]);
    $resp = curl_exec($ch);
    $status = (int)curl_getinfo($ch, CURLINFO_HTTP_CODE);
    curl_close($ch);
    return ($resp !== false && $status >= 200 && $status < 300) ? (string)$resp : null;
}

function definir_cookie(string $valor, int $expira): void
{
    setcookie(COOKIE, $valor, [
        'expires'  => $expira,
        'path'     => '/p/',
        'secure'   => true,
        'httponly' => true,
        // Lax: o cookie vai junto quando você abre uma prévia vindo do webmail ou do WhatsApp Web,
        // então suas visitas não contam como do cliente. Login e saída são POST (Lax bloqueia de fora).
        'samesite' => 'Lax',
    ]);
}

function redirecionar(): void
{
    header('Location: ' . strtok((string)($_SERVER['REQUEST_URI'] ?? 'painel.php'), '?'), true, 303);
    exit;
}

function e($s): string
{
    return htmlspecialchars((string)$s, ENT_QUOTES | ENT_SUBSTITUTE, 'UTF-8');
}

function quando(?string $iso, string $formato = 'd/m/Y H:i'): string
{
    if (!$iso) {
        return '';
    }
    try {
        return (new DateTime($iso))->setTimezone(new DateTimeZone('America/Sao_Paulo'))->format($formato);
    } catch (Exception $ex) {
        return '';
    }
}

function estilo(): string
{
    return <<<CSS
:root{--fundo:#F6F5F1;--tinta:#1F2E29;--suave:#5F6B66;--linha:#E2DFD6;--branco:#FFF;--rosa:#E6246B;--verde:#1E7A4F;--verde-claro:#E3F1E9}
*{box-sizing:border-box}
body{margin:0;font-family:system-ui,-apple-system,"Segoe UI",sans-serif;font-size:15px;line-height:1.5;color:var(--tinta);background:var(--fundo)}
a{color:inherit}
.topo{display:flex;align-items:center;justify-content:space-between;gap:16px;padding:18px 28px;border-bottom:1px solid var(--linha);background:var(--branco)}
.topo h1{font-size:18px;margin:0;font-weight:600}
.topo h1 span{color:var(--rosa)}
main{max-width:1280px;margin:0 auto;padding:24px 28px 64px}
.cartoes{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin-bottom:22px}
.cartao{background:var(--branco);border:1px solid var(--linha);border-radius:10px;padding:14px 16px}
.cartao b{display:block;font-size:28px;font-weight:600;font-variant-numeric:tabular-nums;line-height:1.2}
.cartao small{color:var(--suave)}
.filtros{display:flex;flex-wrap:wrap;gap:10px;margin-bottom:12px;align-items:center}
input,select,button{font:inherit;color:inherit}
.filtros input,.filtros select{padding:8px 10px;border:1px solid var(--linha);border-radius:8px;background:var(--branco)}
.filtros input{flex:1;min-width:220px}
.contagem{color:var(--suave);margin-left:auto}
.tabela{overflow-x:auto;background:var(--branco);border:1px solid var(--linha);border-radius:10px}
table{width:100%;border-collapse:collapse}
th,td{text-align:left;padding:10px 12px;border-bottom:1px solid var(--linha);vertical-align:top;white-space:nowrap}
th{font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--suave);font-weight:600;background:#FBFAF7;position:sticky;top:0}
tr:last-child td{border-bottom:0}
td.nome{white-space:normal;min-width:220px}
td.nome small{display:block;color:var(--suave)}
.num{text-align:right;font-variant-numeric:tabular-nums}
.selo{display:inline-block;padding:2px 9px;border-radius:999px;font-size:12.5px;font-weight:600}
.selo.abriu{background:var(--verde-claro);color:var(--verde)}
.selo.nao{background:#EFEDE7;color:var(--suave)}
.selo.recusado{background:#FBE3EC;color:#A3134A}
.vazio{padding:40px;text-align:center;color:var(--suave)}
.btn{padding:8px 14px;border:1px solid var(--linha);border-radius:8px;background:var(--branco);cursor:pointer}
.btn:hover{border-color:var(--tinta)}
.btn.principal{background:var(--tinta);border-color:var(--tinta);color:#fff;width:100%;padding:11px}
.login{min-height:100vh;display:grid;place-items:center;padding:24px}
.login form{background:var(--branco);border:1px solid var(--linha);border-radius:12px;padding:28px;width:min(360px,100%)}
.login h1{font-size:20px;margin:0 0 18px}
.login input{width:100%;padding:10px 12px;border:1px solid var(--linha);border-radius:8px;margin-bottom:12px}
.erro{color:#A3134A;margin:0 0 12px}
.dica{color:var(--suave);font-size:13px;margin:14px 0 0}
.secao{font-size:16px;margin:30px 0 6px}
.grupos{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:12px;margin-top:14px}
.grupo{background:var(--branco);border:1px solid var(--linha);border-radius:10px;padding:6px 4px 4px}
.grupo h3{font-size:13.5px;margin:8px 12px 4px}
.grupo th,.grupo td{padding:6px 12px}
.grupo td.rotulo{white-space:normal}
.barra{display:inline-block;vertical-align:middle;width:90px;height:8px;border-radius:4px;background:#EFEDE7;overflow:hidden;margin-right:8px}
.barra span{display:block;height:100%;background:var(--verde)}
.pct{font-variant-numeric:tabular-nums;font-weight:600}
CSS;
}

function tela_login(string $erro): void
{
    echo '<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">'
       . '<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">'
       . '<title>Painel de envios | Saffier</title><style>' . estilo() . '</style></head><body>'
       . '<div class="login"><form method="post" autocomplete="on">'
       . '<h1>Painel de envios</h1>'
       . ($erro !== '' ? '<p class="erro">' . e($erro) . '</p>' : '')
       . '<input type="hidden" name="acao" value="entrar">'
       . '<input type="password" name="senha" placeholder="Senha" autocomplete="current-password" required autofocus>'
       . '<button class="btn principal" type="submit">Entrar</button>'
       . '</form></div></body></html>';
}

/** Taxa de abertura da prévia por horário, dia, ramo, MEI e tipo de e-mail. */
function relatorio(array $linhas): void
{
    $dias = ['Dom', 'Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb'];
    $grupos = [
        'Horário do envio'  => fn($l) => quando($l['enviado_em'] ?? null, 'H') . 'h',
        'Dia da semana'     => fn($l) => $dias[(int)quando($l['enviado_em'] ?? null, 'w')],
        'Ramo'              => fn($l) => ucfirst(str_replace('custom/', '', (string)($l['ramo'] ?? ''))) ?: 'Sem dado',
        'Tipo de empresa'   => fn($l) => ($l['mei'] ?? null) === null ? 'Sem dado' : ($l['mei'] ? 'MEI' : 'Empresa (não MEI)'),
        'E-mail do cliente' => fn($l) => ($l['email_gratuito'] ?? null) === null ? 'Sem dado'
                                         : ($l['email_gratuito'] ? 'Gmail/Hotmail etc. (assunto "Site para…")'
                                                                  : 'Domínio próprio (assunto "Uma ideia para o site de…")'),
    ];

    $enviados = array_values(array_filter($linhas, fn($l) => ($l['status'] ?? '') === 'enviado'));
    $horas = [];
    foreach ($enviados as $l) {
        if (!empty($l['primeira_abertura']) && !empty($l['enviado_em'])) {
            $horas[] = (strtotime($l['primeira_abertura']) - strtotime($l['enviado_em'])) / 3600;
        }
    }
    sort($horas);
    $mediana = $horas ? $horas[intdiv(count($horas), 2)] : null;

    echo '<h2 class="secao">Relatório: quem abre a prévia</h2>';
    if (!$enviados) {
        echo '<p class="dica">Aparece aqui depois dos primeiros envios.</p>';
        return;
    }
    echo '<p class="dica">"Abriu" = clicou no link e abriu a prévia (pessoas; robôs e suas visitas logado não contam).'
       . ($mediana !== null ? ' Tempo típico entre o envio e a primeira abertura: <b>'
           . ($mediana < 1 ? round($mediana * 60) . ' min' : ($mediana < 48 ? round($mediana, 1) . ' h' : round($mediana / 24, 1) . ' dias'))
           . '</b>.' : '')
       . ' Com menos de 30 envios num grupo, a diferença ainda pode ser sorte.</p>';
    echo '<div class="grupos">';
    foreach ($grupos as $titulo => $chave) {
        $g = [];
        foreach ($enviados as $l) {
            $k = $chave($l);
            $g[$k] ??= [0, 0];
            $g[$k][0]++;
            if ((int)($l['aberturas'] ?? 0) > 0) {
                $g[$k][1]++;
            }
        }
        if ($titulo === 'Horário do envio') {
            ksort($g, SORT_NATURAL);
        } elseif ($titulo === 'Dia da semana') {
            uksort($g, fn($a, $b) => array_search($a, $dias) <=> array_search($b, $dias));
        } else {
            uasort($g, fn($a, $b) => $b[0] <=> $a[0]);
        }
        echo '<div class="grupo"><h3>' . e($titulo) . '</h3><table><thead><tr><th></th>'
           . '<th class="num">Enviados</th><th class="num">Abriram</th><th>Taxa</th></tr></thead><tbody>';
        foreach ($g as $nome => [$n, $ab]) {
            $taxa = $n ? round(100 * $ab / $n) : 0;
            echo '<tr><td class="rotulo">' . e($nome) . '</td><td class="num">' . $n . '</td><td class="num">' . $ab . '</td>'
               . '<td><div class="barra"><span style="width:' . $taxa . '%"></span></div><b class="pct">' . $taxa . '%</b></td></tr>';
        }
        echo '</tbody></table></div>';
    }
    echo '</div>';
}

function tela_painel(array $linhas): void
{
    $fuso = new DateTimeZone('America/Sao_Paulo');
    $hoje = (new DateTime('now', $fuso))->format('Y-m-d');
    $semana = (new DateTime('-7 days', $fuso))->format('Y-m-d');

    $enviados = $hoje_n = $semana_n = $abriram = 0;
    $ramos = [];
    foreach ($linhas as $l) {
        if (($l['status'] ?? '') !== 'enviado') {
            continue;
        }
        $enviados++;
        $dia = quando($l['enviado_em'] ?? null, 'Y-m-d');
        if ($dia === $hoje) {
            $hoje_n++;
        }
        if ($dia >= $semana) {
            $semana_n++;
        }
        if ((int)($l['aberturas'] ?? 0) > 0) {
            $abriram++;
        }
    }
    foreach ($linhas as $l) {
        if (!empty($l['ramo'])) {
            $ramos[(string)$l['ramo']] = true;
        }
    }
    ksort($ramos);
    $taxa = $enviados ? round(100 * $abriram / $enviados) : 0;

    echo '<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">'
       . '<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">'
       . '<title>Painel de envios | Saffier</title><style>' . estilo() . '</style></head><body>';
    echo '<header class="topo"><h1>Saffier <span>·</span> Painel de envios</h1>'
       . '<form method="post"><input type="hidden" name="acao" value="sair"><button class="btn" type="submit">Sair</button></form></header>';
    echo '<main>';
    echo '<section class="cartoes">'
       . '<div class="cartao"><b>' . $enviados . '</b><small>e-mails enviados</small></div>'
       . '<div class="cartao"><b>' . $hoje_n . '</b><small>enviados hoje</small></div>'
       . '<div class="cartao"><b>' . $semana_n . '</b><small>últimos 7 dias</small></div>'
       . '<div class="cartao"><b>' . $abriram . '</b><small>abriram a prévia</small></div>'
       . '<div class="cartao"><b>' . $taxa . '%</b><small>taxa de abertura</small></div>'
       . '</section>';

    relatorio($linhas);

    echo '<h2 class="secao">Envios</h2>';
    echo '<div class="filtros">'
       . '<input id="busca" type="search" placeholder="Buscar por nome, e-mail, bairro ou CNPJ">'
       . '<select id="f-abertura"><option value="">Todos</option><option value="sim">Só quem abriu</option><option value="nao">Não abriram</option><option value="recusado">Recusados</option></select>'
       . '<select id="f-ramo"><option value="">Todos os ramos</option>';
    foreach (array_keys($ramos) as $r) {
        echo '<option value="' . e($r) . '">' . e(ucfirst(str_replace('custom/', '', $r))) . '</option>';
    }
    echo '</select><span class="contagem" id="contagem"></span></div>';

    echo '<div class="tabela"><table><thead><tr>'
       . '<th>Enviado em</th><th>Empresa</th><th>Ramo</th><th>E-mail</th><th>Telefone</th>'
       . '<th>Situação</th><th class="num">Aberturas</th><th>Última abertura</th><th>Prévia</th>'
       . '</tr></thead><tbody>';
    if (!$linhas) {
        echo '<tr><td colspan="9" class="vazio">Nenhum envio registrado ainda.</td></tr>';
    }
    foreach ($linhas as $l) {
        $ab = (int)($l['aberturas'] ?? 0);
        $recusado = ($l['status'] ?? '') !== 'enviado';
        $situacao = $recusado ? 'recusado' : ($ab > 0 ? 'sim' : 'nao');
        $selo = $recusado ? '<span class="selo recusado">Recusado</span>'
              : ($ab > 0 ? '<span class="selo abriu">Abriu</span>' : '<span class="selo nao">Não abriu</span>');
        $busca = mb_strtolower(implode(' ', [$l['nome'] ?? '', $l['email'] ?? '', $l['bairro'] ?? '', $l['cnpj'] ?? '', $l['slug'] ?? '']));
        $link = !empty($l['slug']) ? '/p/' . rawurlencode((string)$l['slug']) : '';
        echo '<tr data-busca="' . e($busca) . '" data-abertura="' . $situacao . '" data-ramo="' . e($l['ramo'] ?? '') . '">'
           . '<td>' . e(quando($l['enviado_em'] ?? null)) . '</td>'
           . '<td class="nome">' . e($l['nome'] ?? '') . '<small>' . e($l['bairro'] ?? '') . '</small></td>'
           . '<td>' . e(ucfirst(str_replace('custom/', '', (string)($l['ramo'] ?? '')))) . '</td>'
           . '<td><a href="mailto:' . e($l['email'] ?? '') . '">' . e($l['email'] ?? '') . '</a></td>'
           . '<td>' . e($l['telefone'] ?? '') . '</td>'
           . '<td>' . $selo . '</td>'
           . '<td class="num">' . $ab . '</td>'
           . '<td>' . e(quando($l['ultima_abertura'] ?? null)) . '</td>'
           . '<td>' . ($link ? '<a href="' . e($link) . '" target="_blank" rel="noopener">abrir</a>' : '') . '</td>'
           . '</tr>';
    }
    echo '</tbody></table></div>';
    echo '<p class="dica">Abrir a prévia por aqui não conta como abertura do cliente nem dispara o aviso por e-mail.</p>';
    echo '</main>';
    echo <<<JS
<script>
(function(){
  var busca=document.getElementById('busca'),fa=document.getElementById('f-abertura'),fr=document.getElementById('f-ramo'),
      cont=document.getElementById('contagem'),linhas=[].slice.call(document.querySelectorAll('tbody tr[data-busca]'));
  function filtrar(){
    var q=busca.value.trim().toLowerCase(),a=fa.value,r=fr.value,n=0;
    linhas.forEach(function(tr){
      var ok=(!q||tr.dataset.busca.indexOf(q)>-1)&&(!a||tr.dataset.abertura===a)&&(!r||tr.dataset.ramo===r);
      tr.style.display=ok?'':'none'; if(ok)n++;
    });
    cont.textContent=n+' de '+linhas.length;
  }
  [busca,fa,fr].forEach(function(el){el.addEventListener('input',filtrar);});
  filtrar();
})();
</script>
JS;
    echo '</body></html>';
}
