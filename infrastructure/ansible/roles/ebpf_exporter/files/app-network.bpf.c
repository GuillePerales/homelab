// Bytes de red por aplicación (proceso, no hilo) para ebpf_exporter.
//
// Cuenta lo que cada proceso envía y recibe por TCP y UDP (v4 y v6) en la capa de sockets,
// es decir, bytes de datos de aplicación: sin cabeceras, sin retransmisiones y sin el tráfico
// que el kernel mueve por su cuenta (forwarding, ARP, ICMP). El tráfico por loopback se
// ignora cuando el socket está conectado.
//
// El nombre sale del hilo líder del proceso (group_leader), no del hilo que hace la llamada:
// un navegador o Steam tienen decenas de hilos con nombres propios.
#include <vmlinux.h>
#include <bpf/bpf_helpers.h>
#include <bpf/bpf_tracing.h>
#include <bpf/bpf_core_read.h>

#define MAX_ENTRIES 1024

#define DIR_TX 1
#define DIR_RX 2
#define PROTO_TCP 1
#define PROTO_UDP 2

#define AF_INET 2
#define AF_INET6 10
#define IPPROTO_TCP_N 6
#define IPPROTO_UDP_N 17
#define MSG_PEEK 2

struct key_t {
    char comm[16];
    u8 direction;
    u8 protocol;
}; // 18 bytes, sin relleno: tiene que sumar lo mismo que las etiquetas de app-network.yaml

struct {
    __uint(type, BPF_MAP_TYPE_LRU_HASH);
    __uint(max_entries, MAX_ENTRIES);
    __type(key, struct key_t);
    __type(value, u64);
} app_network_bytes_total SEC(".maps");

static __always_inline bool is_loopback(const struct sock *sk)
{
    u16 family = BPF_CORE_READ(sk, __sk_common.skc_family);

    if (family == AF_INET) {
        // Dirección en orden de red: el primer byte es el primero en memoria.
        u32 daddr = BPF_CORE_READ(sk, __sk_common.skc_daddr);
        return (daddr & 0xff) == 127;
    }

    if (family == AF_INET6) {
        struct in6_addr d = BPF_CORE_READ(sk, __sk_common.skc_v6_daddr);
        return d.in6_u.u6_addr32[0] == 0 && d.in6_u.u6_addr32[1] == 0 && d.in6_u.u6_addr32[2] == 0 &&
               d.in6_u.u6_addr32[3] == __builtin_bswap32(1);
    }

    return false;
}

static __always_inline int account(const struct sock *sk, long bytes, u8 direction)
{
    // Los tracepoints ven todos los sockets: solo interesan TCP y UDP sobre IPv4 o IPv6
    u16 family = BPF_CORE_READ(sk, __sk_common.skc_family);
    u16 ipproto = BPF_CORE_READ(sk, sk_protocol);
    u8 protocol = ipproto == IPPROTO_TCP_N ? PROTO_TCP : ipproto == IPPROTO_UDP_N ? PROTO_UDP : 0;

    if (bytes <= 0 || !protocol || (family != AF_INET && family != AF_INET6) || is_loopback(sk)) {
        return 0;
    }

    struct task_struct *task = (struct task_struct *)bpf_get_current_task_btf();
    struct key_t key = {};

    BPF_CORE_READ_STR_INTO(&key.comm, task, group_leader, comm);
    key.direction = direction;
    key.protocol = protocol;

    u64 *value = bpf_map_lookup_elem(&app_network_bytes_total, &key);
    if (value) {
        __sync_fetch_and_add(value, bytes);
    } else {
        u64 initial = bytes;
        bpf_map_update_elem(&app_network_bytes_total, &key, &initial, BPF_NOEXIST);
    }

    return 0;
}

// Se engancha en los tracepoints de la capa de sockets y no en tcp_sendmsg y compañía: en un
// kernel compilado con LTO y AutoFDO (CachyOS) esas funciones quedan incrustadas en sus llamantes
// y las sondas enganchan sin error pero no se disparan. Los tracepoints son puntos fijos.
// ret son los bytes enviados o recibidos; un error es negativo.
SEC("tp_btf/sock_send_length")
int BPF_PROG(socket_send, struct sock *sk, int ret, int flags)
{
    return account(sk, ret, DIR_TX);
}

SEC("tp_btf/sock_recv_length")
int BPF_PROG(socket_recv, struct sock *sk, int ret, int flags)
{
    if (flags & MSG_PEEK) {
        return 0; // mirar sin consumir: se contaría dos veces
    }

    return account(sk, ret, DIR_RX);
}

char LICENSE[] SEC("license") = "GPL";
