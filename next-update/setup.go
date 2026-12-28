package nextupdate

import (
	"errors"
	"os"
	"path/filepath"
)

// VerifiedRecoveryTarget reports only the retained authenticated prior slot or receipt.
// RecoverPrevious repeats all checks under the exclusive close/activation gate;
// a change between displaying this result and committing cannot be accepted.
func (i *Installer) VerifiedRecoveryTarget() (string, bool, error) {
	if i == nil {
		return "", false, errors.New("missing install coordinator")
	}
	l, err := takeLock(filepath.Join(i.root, activationLock), false)
	if err != nil {
		return "", false, err
	}
	defer l.Close()
	s, err := i.state()
	if err != nil {
		return "", false, err
	}
	if s.Previous == nil {
		return "", false, nil
	}
	if _, _, _, _, err := i.recoveryReceipt(*s.Previous); err != nil {
		return "", false, err
	}
	return s.Previous.Version, true, nil
}

// FirstRunPolicyPending detects only absence of a setting on a healthy install.
// Corrupted settings are never interpreted as consent.
func (i *Installer) FirstRunPolicyPending() (bool, error) {
	if i == nil {
		return false, errors.New("missing install coordinator")
	}
	lease, err := i.OpenActive()
	if err != nil {
		return false, err
	}
	defer lease.Close()
	_, err = readRegular(filepath.Join(i.root, policyRecord), 64)
	if errors.Is(err, os.ErrNotExist) {
		return true, nil
	}
	if err != nil {
		return false, err
	}
	_, err = i.AutomaticPolicy()
	return false, err
}
