# Golden files from an independent implementation (docs/06-validation.md, layer 2).
#
# Input:  cells.csv (a, n_drug, n_event, n), a fixed sample of real cells.
# Output: golden_measures.csv  closed-form measures computed here from first principles;
#         golden_mgps.csv      openEBGM's EBGM, EB05, EB95 under openEBGM's own fit;
#         golden_hyper.csv     that fit, and openEBGM's log-likelihood of it on the
#                              unsquashed cells (its component-truncated form).
# Run with run_golden.sh; R is not needed afterwards.

suppressPackageStartupMessages(library(openEBGM))
args <- commandArgs(trailingOnly = TRUE)
dir <- if (length(args)) args[1] else "."

# Doubles, not integers: n_drug * n_event overflows 32-bit integers.
cells <- read.csv(file.path(dir, "cells.csv"), colClasses = "numeric")
a <- cells$a; nd <- cells$n_drug; ne <- cells$n_event; n <- cells$n
b <- nd - a; c <- ne - a; d <- n - nd - ne + a
E <- nd * ne / n

# Haldane-Anscombe: 0.5 added to every cell of a table with a zero in b, c or d.
h <- ifelse(b == 0 | c == 0 | d == 0, 0.5, 0)
ka <- a + h; kb <- b + h; kc <- c + h; kd <- d + h
z <- qnorm(0.975)

prr <- (ka / (ka + kb)) / (kc / (kc + kd))
se_prr <- sqrt(1 / ka - 1 / (ka + kb) + 1 / kc - 1 / (kc + kd))
lror <- log(ka) + log(kd) - log(kb) - log(kc)
se_ror <- sqrt(1 / ka + 1 / kb + 1 / kc + 1 / kd)
num <- n * pmax(abs(a * d - b * c) - n / 2, 0)^2
den <- (a + b) * (c + d) * (a + c) * (b + d)
chi2 <- ifelse(den > 0, num / den, 0)
shape <- a + 0.5; rate <- E + 0.5

write.csv(data.frame(
  expected = E,
  prr = prr, prr_lower = prr * exp(-z * se_prr), prr_upper = prr * exp(z * se_prr),
  ror = exp(lror), ror_lower = exp(lror - z * se_ror), ror_upper = exp(lror + z * se_ror),
  ror_p = pnorm(lror / se_ror, lower.tail = FALSE),
  ror_q = p.adjust(pnorm(lror / se_ror, lower.tail = FALSE), method = "BH"),
  chi2_yates = chi2,
  ic = log2(shape / rate),
  ic025 = log2(qgamma(0.025, shape = shape, rate = rate)),
  ic975 = log2(qgamma(0.975, shape = shape, rate = rate))
), file.path(dir, "golden_measures.csv"), row.names = FALSE)

# MGPS, entirely by openEBGM: its squashing, its optimiser, its posterior code.
dat <- data.frame(N = a, E = E)
sq <- autoSquash(dat)
theta_init <- data.frame(
  alpha1 = c(0.2, 0.2, 0.5, 1.0, 0.1), beta1 = c(0.1, 0.02, 0.5, 1.0, 0.1),
  alpha2 = c(2.0, 2.0, 5.0, 3.0, 10.0), beta2 = c(4.0, 2.0, 5.0, 1.5, 10.0),
  p = c(1 / 3, 0.1, 0.5, 0.2, 0.05)
)
fit <- autoHyper(sq, theta_init = theta_init, squashed = TRUE, zeroes = FALSE, N_star = 1,
                 max_pts = nrow(sq) + 1)  # its squashing leaves > 20,000 points here
theta <- fit$estimates
qn <- Qn(theta, N = a, E = E)
write.csv(data.frame(
  ebgm = ebgm(theta, N = a, E = E, qn = qn, digits = 12),  # default rounds to 2
  eb05 = quantBisect(5, theta, N = a, E = E, qn = qn, digits = 6),
  eb95 = quantBisect(95, theta, N = a, E = E, qn = qn, digits = 6)
), file.path(dir, "golden_mgps.csv"), row.names = FALSE)

write.csv(data.frame(
  alpha1 = theta[[1]], beta1 = theta[[2]], alpha2 = theta[[3]], beta2 = theta[[4]],
  p = theta[[5]],
  # negLL with N_star = 1 is the likelihood autoHyper maximises (zeroes = FALSE):
  # each component truncated at zero separately, as in DuMouchel and Pregibon (2001).
  log_likelihood = -negLL(theta, N = a, E = E, N_star = 1),
  method = fit$method, openEBGM = as.character(packageVersion("openEBGM")),
  R = paste(R.version$major, R.version$minor, sep = ".")
), file.path(dir, "golden_hyper.csv"), row.names = FALSE)
cat("golden files written for", nrow(cells), "cells\n")
