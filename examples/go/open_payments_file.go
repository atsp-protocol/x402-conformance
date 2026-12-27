package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"runtime"
	"time"
)

// The file behind open_payments.go. One line of JSON for each change, on the disk before the call returns; the last line of a
// payment is what holds. A write that a crash cut off is the last line without an end, and is left out at the next start; any
// other damaged line stops the shop, because a payment that nobody remembers is a buyer who pays twice.
//
// One process for each file: the operating system's lock on <file>.lock says so, and lets go when the process ends (Linux and
// macOS, on a disk of their own; on Windows the lock file is opened for one process alone, which was compiled and not tried).
type openRow struct {
	Key    string `json:"key"`
	Opened string `json:"opened,omitempty"`
	Payer  string `json:"payer,omitempty"`
	At     int64  `json:"at,omitempty"`
	Gone   bool   `json:"gone,omitempty"`
}

type openPaymentsFile struct {
	path      string
	rows      map[string]openRow
	lock, f   *os.File
	nextSweep time.Time
}

const days30 = 30 * 24 * time.Hour

func openFile(path string) (*openPaymentsFile, error) {
	o := &openPaymentsFile{path: path, rows: map[string]openRow{}}
	// A shop is started again the moment it was ended: the one before it may be on its way out.
	for patience := time.Now().Add(5 * time.Second); ; time.Sleep(100 * time.Millisecond) {
		lock, held, err := lockFile(path + ".lock")
		if err == nil {
			o.lock = lock
			break
		}
		if !held {
			return nil, err
		}
		if time.Now().After(patience) {
			return nil, fmt.Errorf("%s is in use by another shop: one process for each file", path)
		}
	}
	err := o.read()
	if err == nil {
		err = o.sweep()
	}
	if err != nil {
		o.close()
		return nil, err
	}
	return o, nil
}

func (o *openPaymentsFile) read() error {
	data, err := os.ReadFile(o.path)
	if err != nil && !errors.Is(err, fs.ErrNotExist) {
		return err
	}
	lines := bytes.Split(data, []byte("\n"))
	for i, line := range lines {
		if len(line) == 0 {
			continue
		}
		var row openRow
		if err := json.Unmarshal(line, &row); err != nil || row.Key == "" || !row.Gone && (row.Opened == "" || row.At == 0) {
			if i == len(lines)-1 {
				break // no line end behind it: the write that a crash cut off
			}
			return fmt.Errorf("%s line %d is damaged", o.path, i+1)
		}
		if row.Gone {
			delete(o.rows, row.Key)
		} else {
			o.rows[row.Key] = row
		}
	}
	return nil
}

// sweep leaves out what is too old, and writes the file anew beside the old one.
func (o *openPaymentsFile) sweep() error {
	var all bytes.Buffer
	for key, row := range o.rows {
		if time.Since(time.UnixMilli(row.At)) > days30 {
			delete(o.rows, key)
			continue
		}
		line, err := json.Marshal(row)
		if err != nil {
			return err
		}
		all.Write(append(line, '\n'))
	}
	fresh, err := os.OpenFile(o.path+".tmp", os.O_WRONLY|os.O_CREATE|os.O_TRUNC, 0o600)
	if err != nil {
		return err
	}
	_, err = fresh.Write(all.Bytes())
	if err == nil {
		err = fresh.Sync()
	}
	if err = errors.Join(err, fresh.Close()); err != nil {
		return err
	}
	o.shut()
	if err := os.Rename(o.path+".tmp", o.path); err != nil {
		return err
	}
	if runtime.GOOS != "windows" { // there a folder can't be written through
		folder, err := os.Open(filepath.Dir(o.path))
		if err != nil {
			return err
		}
		if err := errors.Join(folder.Sync(), folder.Close()); err != nil {
			return err
		}
	}
	if o.f, err = os.OpenFile(o.path, os.O_WRONLY|os.O_APPEND, 0o600); err != nil {
		o.f = nil
		return err
	}
	o.nextSweep = time.Now().Add(time.Hour)
	return nil
}

// append gives an error when the line isn't safely on the disk.
func (o *openPaymentsFile) append(row openRow) error {
	if o.lock == nil {
		return fmt.Errorf("%s is closed", o.path)
	}
	if o.f == nil || time.Now().After(o.nextSweep) {
		if err := o.sweep(); err != nil {
			return err
		}
	}
	line, err := json.Marshal(row)
	if err != nil {
		return err
	}
	before, err := o.f.Stat()
	if err == nil {
		if _, err = o.f.Write(append(line, '\n')); err == nil {
			err = o.f.Sync()
		}
	}
	if err != nil && (before == nil || o.f.Truncate(before.Size()) != nil) {
		o.shut() // the next write makes the file anew
	}
	return err
}

func (o *openPaymentsFile) write(row openRow) error {
	if err := o.append(row); err != nil {
		return err
	}
	o.rows[row.Key] = row
	return nil
}

func (o *openPaymentsFile) forget(key string) error {
	if _, known := o.rows[key]; !known {
		return nil
	}
	if err := o.append(openRow{Key: key, Gone: true}); err != nil {
		return err
	}
	delete(o.rows, key)
	return nil
}

func (o *openPaymentsFile) shut() {
	if o.f != nil {
		_ = o.f.Close()
	}
	o.f = nil
}

func (o *openPaymentsFile) close() {
	o.shut()
	if o.lock != nil {
		_ = o.lock.Close()
	}
	o.lock = nil
}
