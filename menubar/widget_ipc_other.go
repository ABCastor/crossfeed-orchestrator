//go:build !linux

package main

import "errors"

func listenPanel(chan<- struct{}) (func(), error) { return func() {}, nil }

func sendPanelToggle() error { return errors.New("the toggle command requires the Linux tray") }
