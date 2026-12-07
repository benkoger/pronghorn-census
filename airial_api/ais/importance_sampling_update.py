import numpy as np

class ImportanceSamplingUpdate:
    def __init__(self, update_weighting = 'uniform'):
        self.fs = []
        self.estimators = []
        self.weights = []
        self.variance_estimates = []
        self.variance_estimate_unnormalized = []
        self.variance_normalizer = []
        self.helper1 = []
        self.helper2 = []
        self.helper3 = []
        self.v1 = []
        self.v2 = []
        self.v3 = []
        self.variance_estimates1 = []
        self.variance_estimates2 = []
        self.mean_estimates = []
        self.prefixes = [0]
        self.true_vars = []
        self.qs = []
        self.variance_weighter = update_weighting
        self.var_data = []
        self.N = 0
        self.size = None
        self.next_size = None

    def append_estimator(self, q, f, index, new_f, new_index, mask, latest_mean = None):
        q = np.array(q)
        means = np.mean(np.array(f) / q[index])
        estimator = np.sum(self.fs) + means
        self.estimators.append(estimator)
        self.N += 1
        if self.size is None:
            self.size = len(q)
        elif len(new_f) > 0:
            self.size = self.next_size
        S = np.sum(mask)
        self.weights.append(1/S/(S-1)) # SWOR weights
        self.qs.append(q.copy())
        vars = np.mean(np.square(np.array(f) / q[index] - means)) / len(f)
        self.mean_estimates.append(means) # means of IS estimators without labeled f
        self.prefixes.append(np.sum(self.fs))
        self.helper1.append(0)
        self.helper2.append(0)
        self.helper3.append(0)
        self.v1.append(0)
        self.v2.append(0)
        self.v3.append(0)
        self.variance_estimates1.append(0)
        self.variance_estimates2.append(vars)
        self.variance_estimates.append(vars)
        self.variance_estimate_unnormalized.append(vars)
        if len(f) > 1:
            self.variance_normalizer.append(1)
        else:
            self.variance_normalizer.append(0)
        if latest_mean is None:
            latest_mean = np.mean(self.estimators)
        # Every earlier step's running sums at once, element for element the same arithmetic as a
        # loop over them
        f_arr = np.array(f)
        q_now = q[index]
        q_tau = np.array([q_t[index] for q_t in self.qs])   # (N, len(index))
        mean_now = latest_mean - np.array(self.prefixes[:self.N])
        normalizer = np.array(self.variance_normalizer, dtype=float)
        v1, v2, v3 = (np.array(v, dtype=float) for v in (self.v1, self.v2, self.v3))
        h1, h2, h3 = (np.array(h, dtype=float) for h in (self.helper1, self.helper2, self.helper3))
        if self.variance_weighter == 'uniform':
            normalizer += 1
            v1 += h1 + np.mean(q_tau / q_now, axis=1)
            v2 += h2 + np.mean(f_arr / q_now)
            v3 += h3 + np.mean(q_tau / q_now * np.square(f_arr / q_tau), axis=1)
        elif self.variance_weighter == 'LURE':
            S = np.sum(mask)
            normalizer += 1/S/(S-1)
            v1 += (h1 + np.mean(q_tau / q_now, axis=1))/S/(S-1)
            v2 += (h2 + np.mean(f_arr / q_now))/S/(S-1)
            v3 += (h3 + np.mean(q_tau / q_now * np.square(f_arr / q_tau), axis=1))/S/(S-1)
        variances = (v1 * np.square(mean_now) + v3 - 2 * v2 * mean_now) / normalizer / len(f)
        diff_prob = np.array([q_t[new_index] for q_t in self.qs])   # (N, len(new_index))
        diff_f = np.array(new_f)
        h1 += np.sum(diff_prob, axis=1)
        h2 += np.sum(diff_f)
        h3 += np.sum(diff_prob * np.square(diff_f / diff_prob), axis=1)
        self.variance_normalizer = list(normalizer)
        self.v1, self.v2, self.v3 = list(v1), list(v2), list(v3)
        self.helper1, self.helper2, self.helper3 = list(h1), list(h2), list(h3)
        self.variance_estimates = list(variances)

        self.fs.extend(new_f)


    def estimate(self, weights = None, retro = None):
        if self.N == 0:
            return
        if retro is None:
            max_n = self.N
        else:
            max_n = self.N - retro
        if weights is None:
            weights = np.array(self.weights)
        estimators = np.array(self.estimators)
        return np.sum(weights[:max_n] * estimators[:max_n]) / np.sum(weights[:max_n])

    def total_variance(self, weights = None, retro = None):
        if retro is None:
            max_n = self.N
        else:
            max_n = self.N - retro
        if weights is None:
            weights = np.array(self.weights)
        variances = np.array(self.variance_estimates)
        return np.sum(np.square(weights[:max_n]) * variances[:max_n]) / np.square(np.sum(weights[:max_n]))

