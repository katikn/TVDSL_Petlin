// Request-response protocol. Each d_step is one atomic protocol step.
#define ALLOW_STALL 0
#define ALLOW_BAD_REPLY 1
#define ALLOW_UNSOLICITED 1

mtype = { idle, waiting, ack, error };
mtype phase = idle;
bool pending = false;
bool request_id = false;
bool response_id = false;

#define req (phase == waiting)
#define valid_ack ((phase == ack) && pending && (request_id == response_id))

active proctype Protocol() {
    do
    :: d_step {
        phase == idle;
        phase = waiting;
        pending = true;
        request_id = !request_id;
    }
    :: d_step {
        ALLOW_UNSOLICITED && phase == idle;
        phase = ack;
        response_id = request_id;
    }
    :: d_step {
        ALLOW_STALL && phase == waiting;
        skip;
    }
    :: d_step {
        phase == waiting;
        phase = ack;
        response_id = request_id;
    }
    :: d_step {
        ALLOW_BAD_REPLY && phase == waiting;
        phase = ack;
        response_id = !request_id;
    }
    :: d_step {
        valid_ack;
        phase = idle;
        pending = false;
    }
    :: d_step {
        phase == ack && !valid_ack;
        phase = error;
    }
    :: d_step {
        phase == error;
        skip;
    }
    od
}

// Three safety and two liveness properties.
ltl s1_no_error { [] (phase != error) }
ltl s2_pending { [] ((phase == ack) -> pending) }
ltl s3_matching_id { [] ((phase == ack) -> (request_id == response_id)) }
ltl l1_response { [] (req -> <> valid_ack) }
ltl l2_recurrence { [] <> (phase == idle) }
