/*
 * ============================================================
 *  VenueVault — Core Multi-Event Queue & Seat Allocation Engine
 *  File   : ticket_queue.c
 *  Desc   : Per-event, per-category circular array SeatQueue +
 *           partitioned (event_id, seat_category) WaitQueue
 *           linked lists with strict priority + FIFO ordering
 *           and atomic category-matched waitlist promotion.
 * ============================================================
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

/* ─── Constants ──────────────────────────────────────────── */
#define MAX_EVENTS       8
#define MAX_CATEGORIES   3     /* 0=General, 1=VIP, 2=Premium */
#define SEATS_PER_EVENT  50
#define MAX_TICKETS      256
#define MAX_NAME_LEN     64
#define MAX_EVENT_LEN    64
#define MAX_EMAIL_LEN    64
#define MAX_SEAT_TYPE    16

typedef enum {
    CAT_GENERAL = 0,
    CAT_VIP     = 1,
    CAT_PREMIUM = 2
} SeatCategory;

typedef enum {
    PRIORITY_NORMAL = 0,
    PRIORITY_HIGH   = 1,
    PRIORITY_URGENT = 2
} Priority;

typedef enum {
    STATUS_CONFIRMED = 0,
    STATUS_CANCELLED = 1
} TicketStatus;

/* Circular array queue for free seat IDs within ONE (event, category) pool */
typedef struct {
    int slots[SEATS_PER_EVENT + 1];
    int front;
    int rear;
    int size;
    int capacity;
} SeatQueue;

/* Node for one (event_id, category) priority waitlist linked list */
typedef struct WaitNode {
    int              id;
    int              event_id;
    SeatCategory     category;
    char             name[MAX_NAME_LEN];
    char             email[MAX_EMAIL_LEN];
    int              qty;
    Priority         priority;
    time_t           joined_at;
    struct WaitNode *next;
} WaitNode;

typedef struct {
    WaitNode *head;
    WaitNode *tail;
    int       count;
} WaitQueue;

/* Per-event inventory & partitioned queues */
typedef struct {
    int       event_id;
    char      title[MAX_EVENT_LEN];
    SeatQueue cat_seats[MAX_CATEGORIES];
    WaitQueue cat_wait[MAX_CATEGORIES];
    int       seat_owner_booking[SEATS_PER_EVENT + 1]; /* 0=free, else booking id */
} EventState;

typedef struct {
    int          id;
    int          event_id;
    SeatCategory category;
    char         name[MAX_NAME_LEN];
    char         email[MAX_EMAIL_LEN];
    int          seat_numbers[10];
    int          qty;
    TicketStatus status;
    time_t       booked_at;
} Ticket;

typedef struct {
    EventState events[MAX_EVENTS];
    int        event_count;
    Ticket     tickets[MAX_TICKETS];
    int        ticket_count;
    int        next_booking_id;
    int        next_wait_id;
} TicketSystem;

static const char *cat_name(SeatCategory cat) {
    if (cat == CAT_PREMIUM) return "Premium";
    if (cat == CAT_VIP)     return "VIP";
    return "General";
}

/* ─── Circular SeatQueue Operations ──────────────────────── */
void seatqueue_init(SeatQueue *q, int capacity) {
    q->front = 0;
    q->rear = 0;
    q->size = 0;
    q->capacity = capacity;
}

int enqueue_seat(SeatQueue *q, int seat_id) {
    if (q->size >= q->capacity) return 0;
    q->slots[q->rear] = seat_id;
    q->rear = (q->rear + 1) % (q->capacity + 1);
    q->size++;
    return 1;
}

int dequeue_seat(SeatQueue *q) {
    if (q->size == 0) return -1;
    int seat_id = q->slots[q->front];
    q->front = (q->front + 1) % (q->capacity + 1);
    q->size--;
    return seat_id;
}

/* ─── Partitioned WaitQueue Linked List Operations ───────── */
void waitqueue_init(WaitQueue *wq) {
    wq->head = NULL;
    wq->tail = NULL;
    wq->count = 0;
}

/*
 * enqueue_wait()
 * Maintains priority DESC (URGENT > HIGH > NORMAL) and FIFO within same tier.
 */
int enqueue_wait(WaitQueue *wq, int id, int event_id, SeatCategory category,
                 const char *name, const char *email, int qty, Priority priority) {
    WaitNode *node = (WaitNode *)malloc(sizeof(WaitNode));
    if (!node) return 0;
    node->id = id;
    node->event_id = event_id;
    node->category = category;
    node->qty = qty;
    node->priority = priority;
    node->joined_at = time(NULL);
    node->next = NULL;
    strncpy(node->name, name, MAX_NAME_LEN - 1);
    node->name[MAX_NAME_LEN - 1] = '\0';
    strncpy(node->email, email, MAX_EMAIL_LEN - 1);
    node->email[MAX_EMAIL_LEN - 1] = '\0';

    if (wq->head == NULL || node->priority > wq->head->priority) {
        node->next = wq->head;
        wq->head = node;
        if (wq->tail == NULL) wq->tail = node;
    } else {
        WaitNode *cur = wq->head;
        while (cur->next != NULL && cur->next->priority >= node->priority) {
            cur = cur->next;
        }
        node->next = cur->next;
        cur->next = node;
        if (node->next == NULL) wq->tail = node;
    }
    wq->count++;
    return 1;
}

WaitNode *peek_wait(const WaitQueue *wq) {
    return wq->head;
}

WaitNode *dequeue_wait(WaitQueue *wq) {
    if (!wq->head) return NULL;
    WaitNode *node = wq->head;
    wq->head = node->next;
    if (!wq->head) wq->tail = NULL;
    node->next = NULL;
    wq->count--;
    return node;
}

void waitqueue_destroy(WaitQueue *wq) {
    WaitNode *cur = wq->head;
    while (cur) {
        WaitNode *nxt = cur->next;
        free(cur);
        cur = nxt;
    }
    wq->head = wq->tail = NULL;
    wq->count = 0;
}

/* ─── Multi-Event Ticket System Operations ───────────────── */
void ticketsys_init(TicketSystem *sys) {
    sys->event_count = 0;
    sys->ticket_count = 0;
    sys->next_booking_id = 1;
    sys->next_wait_id = 1000;
}

int add_event(TicketSystem *sys, int event_id, const char *title) {
    if (sys->event_count >= MAX_EVENTS) return 0;
    EventState *ev = &sys->events[sys->event_count++];
    ev->event_id = event_id;
    strncpy(ev->title, title, MAX_EVENT_LEN - 1);
    ev->title[MAX_EVENT_LEN - 1] = '\0';
    memset(ev->seat_owner_booking, 0, sizeof(ev->seat_owner_booking));

    /* Seats 1..10 Premium, 11..25 VIP, 26..50 General */
    seatqueue_init(&ev->cat_seats[CAT_PREMIUM], 10);
    seatqueue_init(&ev->cat_seats[CAT_VIP], 15);
    seatqueue_init(&ev->cat_seats[CAT_GENERAL], 25);
    for (int c = 0; c < MAX_CATEGORIES; c++) waitqueue_init(&ev->cat_wait[c]);

    for (int s = 1; s <= 10; s++)  enqueue_seat(&ev->cat_seats[CAT_PREMIUM], s);
    for (int s = 11; s <= 25; s++) enqueue_seat(&ev->cat_seats[CAT_VIP], s);
    for (int s = 26; s <= 50; s++) enqueue_seat(&ev->cat_seats[CAT_GENERAL], s);
    return 1;
}

static EventState *find_event(TicketSystem *sys, int event_id) {
    for (int i = 0; i < sys->event_count; i++) {
        if (sys->events[i].event_id == event_id) return &sys->events[i];
    }
    return NULL;
}

/*
 * book_ticket()
 * Allocates strictly from sys->events[event_id].cat_seats[category].
 * Never mixes events or seat categories.
 */
int book_ticket(TicketSystem *sys, int event_id, SeatCategory category,
                const char *name, const char *email, int qty, Priority computed_pri) {
    EventState *ev = find_event(sys, event_id);
    if (!ev || qty < 1 || qty > 10 || sys->ticket_count >= MAX_TICKETS) return -2;

    SeatQueue *sq = &ev->cat_seats[category];
    WaitQueue *wq = &ev->cat_wait[category];

    if (sq->size < qty) {
        int wid = sys->next_wait_id++;
        enqueue_wait(wq, wid, event_id, category, name, email, qty, computed_pri);
        printf("[Waitlist] Event#%d (%s) %s insufficient (%d < %d) -> queued %s (pri=%d)\n",
               event_id, ev->title, cat_name(category), sq->size, qty, name, computed_pri);
        return -1;
    }

    Ticket *t = &sys->tickets[sys->ticket_count++];
    t->id = sys->next_booking_id++;
    t->event_id = event_id;
    t->category = category;
    t->qty = qty;
    t->status = STATUS_CONFIRMED;
    t->booked_at = time(NULL);
    strncpy(t->name, name, MAX_NAME_LEN - 1);
    t->name[MAX_NAME_LEN - 1] = '\0';
    strncpy(t->email, email, MAX_EMAIL_LEN - 1);
    t->email[MAX_EMAIL_LEN - 1] = '\0';

    for (int i = 0; i < qty; i++) {
        int seat = dequeue_seat(sq);
        t->seat_numbers[i] = seat;
        ev->seat_owner_booking[seat] = t->id;
    }

    printf("[Booked] #%04d Event#%d (%s) %s x%d -> %s\n",
           t->id, event_id, ev->title, cat_name(category), qty, name);
    return t->id;
}

/*
 * cancel_ticket()
 * Frees seats into exact event+category SeatQueue and promotes ONLY matching
 * (event_id, category) waitlist requests whose qty <= available_count.
 */
int cancel_ticket(TicketSystem *sys, int booking_id) {
    for (int i = 0; i < sys->ticket_count; i++) {
        Ticket *t = &sys->tickets[i];
        if (t->id != booking_id || t->status != STATUS_CONFIRMED) continue;
        EventState *ev = find_event(sys, t->event_id);
        if (!ev) return 0;

        t->status = STATUS_CANCELLED;
        SeatQueue *sq = &ev->cat_seats[t->category];
        for (int j = 0; j < t->qty; j++) {
            int s = t->seat_numbers[j];
            ev->seat_owner_booking[s] = 0;
            enqueue_seat(sq, s);
        }
        printf("[Cancelled] #%04d Event#%d %s released %d seat(s)\n",
               t->id, t->event_id, cat_name(t->category), t->qty);

        WaitQueue *wq = &ev->cat_wait[t->category];
        while (peek_wait(wq) != NULL && sq->size >= peek_wait(wq)->qty) {
            WaitNode *w = dequeue_wait(wq);
            printf("[Promote] Event#%d %s -> auto-booking %s (qty=%d, pri=%d)\n",
                   ev->event_id, cat_name(w->category), w->name, w->qty, w->priority);
            book_ticket(sys, w->event_id, w->category, w->name, w->email, w->qty, w->priority);
            free(w);
        }
        return 1;
    }
    return 0;
}

void ticketsys_destroy(TicketSystem *sys) {
    for (int i = 0; i < sys->event_count; i++) {
        for (int c = 0; c < MAX_CATEGORIES; c++) {
            waitqueue_destroy(&sys->events[i].cat_wait[c]);
        }
    }
}

/* Verification self-test + controlled --eval CLI mode */
static int run_eval_mode(void) {
    char cmd[16];
    if (scanf("%15s", cmd) != 1) {
        printf("{\"ok\":false,\"error\":\"Missing command\"}\n");
        return 1;
    }

    if (strcmp(cmd, "ALLOC") == 0) {
        int cap = 0, n_avail = 0, qty = 0;
        if (scanf("%d %d %d", &cap, &n_avail, &qty) != 3 || cap < 1 || cap > SEATS_PER_EVENT || n_avail < 0 || n_avail > cap || qty < 1 || qty > 10) {
            printf("{\"ok\":false,\"error\":\"Invalid ALLOC parameters\"}\n");
            return 1;
        }
        SeatQueue sq;
        seatqueue_init(&sq, cap);
        for (int i = 0; i < n_avail; i++) {
            int s = 0;
            if (scanf("%d", &s) != 1 || s < 1) {
                printf("{\"ok\":false,\"error\":\"Invalid seat ID\"}\n");
                return 1;
            }
            enqueue_seat(&sq, s);
        }
        if (sq.size < qty) {
            printf("{\"ok\":false,\"insufficient\":true,\"available\":%d}\n", sq.size);
            return 0;
        }
        printf("{\"ok\":true,\"allocated\":[");
        for (int i = 0; i < qty; i++) {
            int s = dequeue_seat(&sq);
            printf("%s%d", i > 0 ? "," : "", s);
        }
        printf("],\"remaining\":%d,\"front\":%d,\"rear\":%d}\n", sq.size, sq.front, sq.rear);
        return 0;
    }

    if (strcmp(cmd, "WAITLIST") == 0) {
        int n = 0, avail = 0;
        if (scanf("%d %d", &n, &avail) != 2 || n < 0 || n > 200 || avail < 0 || avail > 500) {
            printf("{\"ok\":false,\"error\":\"Invalid WAITLIST parameters\"}\n");
            return 1;
        }
        WaitQueue wq;
        waitqueue_init(&wq);
        for (int i = 0; i < n; i++) {
            int wid = 0, pri = 0, qty = 0;
            if (scanf("%d %d %d", &wid, &pri, &qty) != 3 || qty < 1 || qty > 10) {
                waitqueue_destroy(&wq);
                printf("{\"ok\":false,\"error\":\"Invalid waitlist item\"}\n");
                return 1;
            }
            Priority p = pri >= 2 ? PRIORITY_URGENT : (pri == 1 ? PRIORITY_HIGH : PRIORITY_NORMAL);
            enqueue_wait(&wq, wid, 1, CAT_GENERAL, "User", "u@vv", qty, p);
        }
        printf("{\"ok\":true,\"promoted\":[");
        int first = 1;
        while (peek_wait(&wq) != NULL && avail >= peek_wait(&wq)->qty) {
            WaitNode *w = dequeue_wait(&wq);
            avail -= w->qty;
            printf("%s{\"id\":%d,\"qty\":%d,\"priority\":%d}", first ? "" : ",", w->id, w->qty, w->priority);
            first = 0;
            free(w);
        }
        printf("],\"remainingWait\":%d,\"remainingSeats\":%d}\n", wq.count, avail);
        waitqueue_destroy(&wq);
        return 0;
    }

    printf("{\"ok\":false,\"error\":\"Unknown command\"}\n");
    return 1;
}

int main(int argc, char **argv) {
    if (argc >= 2 && strcmp(argv[1], "--eval") == 0) {
        return run_eval_mode();
    }

    TicketSystem sys;
    ticketsys_init(&sys);
    add_event(&sys, 1, "Tech Conference 2026");
    add_event(&sys, 2, "Midnight Synth Music Festival");

    /* Exhaust all 10 Premium seats of Event 1 only */
    int b1 = book_ticket(&sys, 1, CAT_PREMIUM, "Alice", "alice@mail.com", 10, PRIORITY_NORMAL);
    /* Event 2 Premium remains completely independent (10 free!) */
    int b2 = book_ticket(&sys, 2, CAT_PREMIUM, "Bob", "bob@mail.com", 2, PRIORITY_NORMAL);
    /* Event 1 Premium is full -> Dave queued ONLY on (Event 1, Premium) */
    int w1 = book_ticket(&sys, 1, CAT_PREMIUM, "Dave", "dave@mail.com", 3, PRIORITY_NORMAL);
    int w2 = book_ticket(&sys, 1, CAT_PREMIUM, "Eve", "eve@mail.com", 2, PRIORITY_URGENT);

    printf("Self-test check: b1=%d b2=%d w1=%d w2=%d ev2_prem_avail=%d\n",
           b1, b2, w1, w2, sys.events[1].cat_seats[CAT_PREMIUM].size);

    /* Cancelling Alice frees Event 1 Premium -> promotes Eve (URGENT) then Dave (NORMAL) */
    cancel_ticket(&sys, b1);
    printf("After cancel b1: ev1_prem_avail=%d ev1_wait_rem=%d\n",
           sys.events[0].cat_seats[CAT_PREMIUM].size, sys.events[0].cat_wait[CAT_PREMIUM].count);

    ticketsys_destroy(&sys);
    return 0;
}
