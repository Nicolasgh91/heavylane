Output docs/demo.gif

Set Shell bash
Set FontSize 18
Set Width 1100
Set Height 620
Set Padding 18
Set Framerate 20
Set TypingSpeed 40ms
Set Theme "Catppuccin Mocha"
Set WindowBar Colorful

Hide
Type "export PATH=/home/nicogabh/projects/heavylane/.venv/bin:$PATH"
Enter
Type "export HEAVYLANE_STATE_DIR=/tmp/heavylane-demo HOME=/tmp/heavylane-demo"
Enter
Type "rm -rf /tmp/heavylane-demo && mkdir -m 700 /tmp/heavylane-demo && clear"
Enter
Show

Type "# agente A lanza un trabajo pesado"
Enter
Sleep 400ms
Type "heavylane run --label agente-a -- sleep 12 &"
Enter
Sleep 1.5s

Type "# agente B llega y espera"
Enter
Sleep 400ms
Type "heavylane run --label agente-b -- sleep 3 &"
Enter
Sleep 1.5s

Type "heavylane status"
Enter
Sleep 12s
Type "heavylane status"
Enter
Sleep 3s
