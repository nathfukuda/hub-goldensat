@echo off
chcp 65001 >nul
echo ============================================================
echo  Liberando a porta 8050 no Firewall do Windows (entrada TCP)
echo ============================================================
echo.

netsh advfirewall firewall delete rule name="Hub Goldensat 8050" >nul 2>&1
netsh advfirewall firewall add rule name="Hub Goldensat 8050" dir=in action=allow protocol=TCP localport=8050

echo.
if %errorlevel%==0 (
  echo  OK: porta 8050 liberada. Outra maquina da rede ja consegue acessar.
) else (
  echo  FALHOU. Voce abriu este arquivo como ADMINISTRADOR?
  echo  Feche, clique com o botao direito no arquivo e use
  echo  "Executar como administrador".
)
echo.
echo  Para REMOVER a regra depois do teste, rode (como admin):
echo    netsh advfirewall firewall delete rule name="Hub Goldensat 8050"
echo.
pause
