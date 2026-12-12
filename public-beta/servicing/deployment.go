package servicing

import (
	"errors"
	"strconv"
	"strings"
	"time"
)

// Compare the explicit core version first; dates and same-day patch
// suffixes never let an older core replace a newer browser.
type releaseOrder [6]int

var minimumCEF = releaseOrder{1, 3, 0}

func version(raw string) (releaseOrder, error) {
	var out releaseOrder
	bad := errors.New("invalid installed CEF version")
	if date, tail, dated := strings.Cut(raw, "_"); dated {
		if len(date) != 6 {
			return out, bad
		}
		for _, c := range date {
			if c < '0' || c > '9' {
				return out, bad
			}
		}
		if _, err := time.Parse("20060102", "20"+date); err != nil {
			return out, bad
		}
		out[3], _ = strconv.Atoi(date)
		raw = tail
		if strings.HasSuffix(raw, "b") {
			out[5] = 1
			raw = strings.TrimSuffix(raw, "b")
		}
	} else if strings.HasSuffix(raw, "b") {
		// The first lettered maintenance build follows its numeric release.
		out[5] = 1
		raw = strings.TrimSuffix(raw, "b")
	}
	parts := strings.Split(raw, ".")
	if (len(parts) != 3 && len(parts) != 4) || (len(parts) != 3 && out[5] != 0) {
		return out, bad
	}
	for i, part := range parts {
		if len(part) == 0 || len(part) > 6 || (len(part) > 1 && part[0] == '0') {
			return out, bad
		}
		for _, c := range part {
			if c < '0' || c > '9' {
				return out, bad
			}
		}
		n, err := strconv.Atoi(part)
		if err != nil {
			return out, bad
		}
		if i < 3 {
			out[i] = n
		} else {
			if n == 0 {
				return out, bad
			}
			out[4] = n
		}
	}
	return out, nil
}

func orderedAfter(next, current releaseOrder) bool {
	for i := range next {
		if next[i] != current[i] {
			return next[i] > current[i]
		}
	}
	return false
}

// IsInitialDeployment separates the exact 1.3.0 bootstrap from successors.
func IsInitialDeployment(id string) bool {
	got, e := version(id)
	return e == nil && got[0] == 1 && got[1] == 3 && got[2] == 0 && got[4] == 0 && got[5] == 0
}
