//! A deliberately small comparison language. Unsupported is not a mismatch.
use semver::Version;
use serde::Serialize;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub(crate) enum Comparison {
    NoConstraint,
    Match,
    Mismatch,
    Unverified,
}

#[derive(Clone, Copy, PartialEq, Eq)]
pub(crate) enum Syntax {
    /// Version files and selectors: a partial version is a prefix.
    Pin,
    Npm,
    /// PEP 440: a partial version is padded with zeros.
    Python,
    /// PEP 440 comparisons plus caret, tilde and `||`.
    Poetry,
}

pub(crate) fn compare(
    installed: Option<&str>,
    requirement: Option<&str>,
    syntax: Syntax,
) -> Comparison {
    let Some(requirement) = requirement else {
        return Comparison::NoConstraint;
    };
    match installed
        .and_then(Spec::parse)
        .and_then(|v| satisfies(&v.floor, requirement, syntax))
    {
        Some(true) => Comparison::Match,
        Some(false) => Comparison::Mismatch,
        None => Comparison::Unverified,
    }
}

/// None when any part is outside the language, even if another part would decide.
fn satisfies(installed: &Version, requirement: &str, syntax: Syntax) -> Option<bool> {
    if !matches!(syntax, Syntax::Npm | Syntax::Poetry) {
        return all(installed, requirement, syntax);
    }
    requirement
        .split("||")
        .try_fold(false, |any, part| Some(all(installed, part, syntax)? | any))
}

fn all(installed: &Version, range: &str, syntax: Syntax) -> Option<bool> {
    if syntax == Syntax::Npm && range.contains(',') {
        return None;
    }
    if syntax == Syntax::Npm
        && let Some((low, high)) = range.split_once(" - ")
    {
        return Some(
            clause(installed, ">=", low.trim(), syntax)?
                & clause(installed, "<=", high.trim(), syntax)?,
        );
    }
    let spaced = matches!(syntax, Syntax::Npm | Syntax::Poetry);
    let mut rest = range.trim();
    if rest.is_empty() {
        return (syntax == Syntax::Npm).then_some(true);
    }
    let mut accepted = true;
    loop {
        let op = [
            "===", "~=", "~>", ">=", "<=", "==", "!=", ">", "<", "=", "~", "^",
        ]
        .into_iter()
        .find(|op| rest.starts_with(op))
        .unwrap_or("");
        rest = rest[op.len()..].trim_start();
        let end = rest
            .find(|c: char| c == ',' || spaced && c == ' ')
            .unwrap_or(rest.len());
        accepted &= clause(installed, op, rest[..end].trim(), syntax)?;
        rest = rest[end..].trim_start();
        if let Some(next) = rest.strip_prefix(',') {
            rest = next.trim_start();
        } else if rest.is_empty() {
            return Some(accepted);
        }
    }
}

fn clause(installed: &Version, op: &str, value: &str, syntax: Syntax) -> Option<bool> {
    let spec = Spec::parse(value)?;
    let pep440 = matches!(syntax, Syntax::Python | Syntax::Poetry);
    let equality = matches!(op, "" | "=" | "==" | "!=");
    // Package and interpreter ranges differ for pre-release selection. Only
    // compare pre-releases when the declaration itself is an exact version.
    if !installed.pre.is_empty() && !(equality && spec.parts == 3) {
        return None;
    }
    if spec.wildcard && (pep440 && !equality || spec.parts == 0 && matches!(op, "<" | ">" | "!=")) {
        return None;
    }
    let floor = installed.cmp_precedence(&spec.floor);
    // A stable version is below the ceiling of N parts when it shares them.
    let below = |parts| {
        spec.ceiling(parts)
            .is_none_or(|c| installed.cmp_precedence(&c).is_lt())
    };
    let within = |parts| floor.is_ge() && below(parts);
    let equal = || {
        if spec.parts == 3 || pep440 && !spec.wildcard {
            floor.is_eq()
        } else {
            within(spec.parts)
        }
    };
    let partial_npm = syntax == Syntax::Npm && spec.parts < 3;
    Some(match op {
        "" if syntax == Syntax::Python => return None,
        "" | "=" | "==" => equal(),
        "!=" if syntax != Syntax::Npm => !equal(),
        ">=" => floor.is_ge(),
        "<" => floor.is_lt(),
        ">" if partial_npm => !below(spec.parts),
        "<=" if partial_npm => below(spec.parts),
        ">" => floor.is_gt(),
        "<=" => floor.is_le(),
        "~=" if pep440 && spec.parts >= 2 => within(spec.parts - 1),
        "~" | "~>" if syntax != Syntax::Python => within(spec.parts.min(2)),
        "^" if syntax != Syntax::Python => {
            // The leftmost nonzero part may not change.
            let numbers = [spec.floor.major, spec.floor.minor, spec.floor.patch];
            let kept = numbers.iter().position(|n| *n != 0).unwrap_or(2) + 1;
            within(kept.min(spec.parts))
        }
        _ => return None,
    })
}

/// A version of up to three parts; missing and wildcard parts are zero in `floor`.
struct Spec {
    floor: Version,
    parts: usize,
    wildcard: bool,
}

impl Spec {
    fn parse(value: &str) -> Option<Self> {
        let value = value.strip_prefix('v').unwrap_or(value);
        if let Ok(floor) = Version::parse(value) {
            return Some(Self {
                floor,
                parts: 3,
                wildcard: false,
            });
        }
        let mut numbers = [0; 3];
        let (mut parts, mut wildcard) = (0, false);
        for (i, part) in value.split('.').enumerate() {
            let number = numbers.get_mut(i)?;
            if matches!(part, "*" | "x" | "X") {
                wildcard = true;
            } else if wildcard || part.is_empty() || !part.bytes().all(|b| b.is_ascii_digit()) {
                return None;
            } else {
                *number = part.parse().ok()?;
                parts += 1;
            }
        }
        let [major, minor, patch] = numbers;
        Some(Self {
            floor: Version::new(major, minor, patch),
            parts,
            wildcard,
        })
    }

    /// The first version that no longer shares the leading `parts`; None when unbounded.
    fn ceiling(&self, parts: usize) -> Option<Version> {
        let Version {
            major,
            minor,
            patch,
            ..
        } = self.floor;
        Some(match parts {
            0 => return None,
            1 => Version::new(major.checked_add(1)?, 0, 0),
            2 => Version::new(major, minor.checked_add(1)?, 0),
            _ => Version::new(major, minor, patch.checked_add(1)?),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn ecosystems_handle_partial_versions_differently() {
        assert_eq!(
            compare(Some("22.3.0"), Some("<=22"), Syntax::Npm),
            Comparison::Match
        );
        assert_eq!(
            compare(Some("22.3.0"), Some(">22"), Syntax::Npm),
            Comparison::Mismatch
        );
        assert_eq!(
            compare(Some("3.12.5"), Some("==3.12"), Syntax::Python),
            Comparison::Mismatch
        );
        assert_eq!(
            compare(Some("3.12.5"), Some("==3.12.*"), Syntax::Python),
            Comparison::Match
        );
    }

    #[test]
    fn bounded_ranges_never_guess() {
        for (v, r, expected) in [
            ("24.1.0", ">=22", Comparison::Match),
            ("18.10.0", ">=22", Comparison::Mismatch),
            ("3.12.6", ">=3.10,<3.13", Comparison::Match),
            ("3.13.0", "3.12.x", Comparison::Mismatch),
            ("9.2.1", "9.2", Comparison::Match),
            ("7.0.0", "^7.0.0", Comparison::Match),
            ("7.0.0", "10 || 7", Comparison::Unverified),
            ("7.0.0", "", Comparison::Unverified),
            ("7.0.0", ">=", Comparison::Unverified),
            ("7.0.0", ">=8,garbage", Comparison::Unverified),
            ("1.2.3-beta", ">=1.0.0", Comparison::Unverified),
            ("1.2.3-beta", "1.2.3-beta", Comparison::Match),
        ] {
            assert_eq!(
                compare(Some(v), Some(r), Syntax::Pin),
                expected,
                "{v} vs {r}"
            );
        }
    }

    /// Expected results come from node-semver, `packaging` and poetry-core; regenerate
    /// with `tests/version_ranges.py`.
    #[test]
    fn agrees_with_each_ecosystem_implementation() {
        const RANGES: &[(&str, &str, &str, Option<bool>)] =
            include!("../tests/fixtures/version_ranges.in");
        let mut decided = 0;
        for (ecosystem, installed, range, expected) in RANGES {
            let syntax = match *ecosystem {
                "npm" => Syntax::Npm,
                "python" => Syntax::Python,
                _ => Syntax::Poetry,
            };
            let actual = Spec::parse(installed).and_then(|v| satisfies(&v.floor, range, syntax));
            assert!(
                actual.is_none() || actual == *expected,
                "{ecosystem}: {installed} in {range:?}: got {actual:?}, expected {expected:?}"
            );
            decided += usize::from(actual.is_some());
        }
        // Undecided is safe but useless; almost every valid range must be decided.
        let valid = RANGES.iter().filter(|r| r.3.is_some()).count();
        assert!(decided * 100 >= valid * 97, "decided {decided} of {valid}");
    }
}
