package main

import (
	"log"
	"os"
	"os/signal"
	"syscall"
	"time"
)

func main() {
	client, err := inCluster()
	if err != nil {
		log.Fatal(err)
	}
	localBall := os.Getenv("LOCAL_BALL") == "true"
	log.Printf("namespace=newyear localBall=%t", localBall)
	stop := make(chan os.Signal, 1)
	signal.Notify(stop, os.Interrupt, syscall.SIGTERM)
	ticker := time.NewTicker(time.Second)
	defer ticker.Stop()
	previous := map[string]bool{}
	for {
		current := client.reconcile(localBall)
		reportChanges(previous, current)
		previous = current
		select {
		case <-stop:
			return
		case <-ticker.C:
		}
	}
}
