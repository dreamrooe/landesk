@echo off
chcp 65001 >nul
net session >nul 2>&1
if errorlevel 1 (
  echo 请右键此文件，选择“以管理员身份运行”。
  pause
  exit /b 1
)
netsh advfirewall firewall delete rule name="LanDesk TCP 8765" >nul 2>&1
netsh advfirewall firewall delete rule name="LanDesk UDP 8766" >nul 2>&1
netsh advfirewall firewall add rule name="LanDesk TCP 8765" dir=in action=allow protocol=TCP localport=8765 profile=private
netsh advfirewall firewall add rule name="LanDesk UDP 8766" dir=in action=allow protocol=UDP localport=8766 profile=private
echo.
echo 已放行 LanDesk 默认端口（TCP 8765 / UDP 8766，专用网络）。
echo 如果修改过服务端口，请在 Windows 防火墙中放行对应端口。
pause
