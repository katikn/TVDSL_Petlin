(set-logic QF_BV)
(declare-fun x () (_ BitVec 32))
(assert (not (= (bvadd x (_ bv0 32)) x)))
(check-sat)
