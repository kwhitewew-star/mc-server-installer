// Dragonfly server for MC Server Installer: the library's own main.go plus a console, so the dashboard
// can stop the server, list players and announce (Dragonfly itself reads no console input).
package main

import (
	"bufio"
	"fmt"
	"log/slog"
	"os"
	"sort"
	"strings"
	"sync"
	"time"

	"github.com/df-mc/dragonfly/server"
	"github.com/df-mc/dragonfly/server/player"
	"github.com/df-mc/dragonfly/server/player/chat"
	"github.com/pelletier/go-toml"
)

var (
	mu      sync.Mutex
	online  = map[string]bool{}
)

type quit struct{ player.NopHandler }

func (quit) HandleQuit(p *player.Player) {
	mu.Lock()
	delete(online, p.Name())
	mu.Unlock()
	fmt.Printf("[INFO] %s left the game\n", p.Name())
}

func main() {
	start := time.Now()
	chat.Global.Subscribe(chat.StdoutSubscriber{})
	conf, err := readConfig(slog.Default())
	if err != nil {
		panic(err)
	}
	srv := conf.New()
	srv.CloseOnProgramEnd()
	srv.Listen()
	fmt.Printf("[INFO] Done (%.3fs)! For help, type \"help\"\n", time.Since(start).Seconds())
	go console(srv)
	for p := range srv.Accept() {
		mu.Lock()
		online[p.Name()] = true
		mu.Unlock()
		p.Handle(quit{})
		fmt.Printf("[INFO] %s joined the game\n", p.Name())
	}
}

func names() []string {
	mu.Lock()
	defer mu.Unlock()
	out := make([]string, 0, len(online))
	for n := range online {
		out = append(out, n)
	}
	sort.Strings(out)
	return out
}

func console(srv *server.Server) {
	in := bufio.NewScanner(os.Stdin)
	for in.Scan() {
		line := strings.TrimSpace(strings.TrimPrefix(strings.TrimSpace(in.Text()), "/"))
		cmd, rest, _ := strings.Cut(line, " ")
		switch strings.ToLower(cmd) {
		case "":
		case "stop":
			fmt.Println("[INFO] Stopping the server")
			_ = srv.Close()
			os.Exit(0)
		case "list":
			n := names()
			fmt.Printf("[INFO] There are %d of a max of %d players online: %s\n", len(n), srv.MaxPlayerCount(),
				strings.Join(n, ", "))
		case "say":
			_, _ = chat.Global.WriteString("[Server] " + rest)
		case "help", "?":
			fmt.Println("[INFO] Console commands: stop, list, say <message>")
		default:
			fmt.Printf("[INFO] Unknown command: %s. Console commands: stop, list, say <message>\n", cmd)
		}
	}
}

// readConfig reads config.toml, or writes the default one first.
func readConfig(log *slog.Logger) (server.Config, error) {
	c := server.DefaultConfig()
	var zero server.Config
	if _, err := os.Stat("config.toml"); os.IsNotExist(err) {
		data, err := toml.Marshal(c)
		if err != nil {
			return zero, fmt.Errorf("encode default config: %v", err)
		}
		if err := os.WriteFile("config.toml", data, 0644); err != nil {
			return zero, fmt.Errorf("create default config: %v", err)
		}
		return c.Config(log)
	}
	data, err := os.ReadFile("config.toml")
	if err != nil {
		return zero, fmt.Errorf("read config: %v", err)
	}
	if err := toml.Unmarshal(data, &c); err != nil {
		return zero, fmt.Errorf("decode config: %v", err)
	}
	return c.Config(log)
}
