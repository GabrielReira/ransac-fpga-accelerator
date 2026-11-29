
`timescale 1ns/1ps

module tb_consensus_mm;

    parameter IMAGE_ID = 0;
    localparam REAL_POINTS =
        IMAGE_ID == 0 ? 404 :
        IMAGE_ID == 1 ? 389 :
        IMAGE_ID == 2 ? 562 :
        IMAGE_ID == 3 ? 720 :
        IMAGE_ID == 4 ? 755 : 726;
    localparam IMAGE_NAME =
        IMAGE_ID == 0 ? "solidWhiteCurve" :
        IMAGE_ID == 1 ? "solidWhiteRight" :
        IMAGE_ID == 2 ? "solidYellowCurve" :
        IMAGE_ID == 3 ? "solidYellowCurve2" :
        IMAGE_ID == 4 ? "solidYellowLeft" : "whiteCarLaneSwitch";
    localparam VECTOR_DIR =
        IMAGE_ID == 0 ? "../../verilog/tb/vectors/solidWhiteCurve/" :
        IMAGE_ID == 1 ? "../../verilog/tb/vectors/solidWhiteRight/" :
        IMAGE_ID == 2 ? "../../verilog/tb/vectors/solidYellowCurve/" :
        IMAGE_ID == 3 ? "../../verilog/tb/vectors/solidYellowCurve2/" :
        IMAGE_ID == 4 ? "../../verilog/tb/vectors/solidYellowLeft/" :
                        "../../verilog/tb/vectors/whiteCarLaneSwitch/";

    reg [63:0] real_points [0:REAL_POINTS-1];
    reg [47:0] real_model [0:3];
    reg real_reference [0:REAL_POINTS-1];
    reg real_fixed [0:REAL_POINTS-1];
    reg signed [47:0] reference_a, reference_b, reference_c, reference_t;
    reg signed [15:0] reference_y;
    reg signed [63:0] reference_ay;
    reg signed [79:0] reference_prediction;
    reg signed [80:0] reference_dx;
    reg signed [47:0] reference_x;
    reg expected_uncertainty;
    reg [31:0] decision_value;
    integer reference_count;
    integer read_attempts;


    reg clk = 1'b0;
    reg reset;
    reg [5:0] address;
    reg read, write;
    reg [31:0] writedata;
    reg [3:0] byteenable;
    wire [31:0] readdata;
    wire waitrequest;
    integer errors;
    integer index;
    integer point_writes;
    integer previous_writes;

    always @(posedge clk) begin
        if (!reset && dut.core_point_valid)
            point_writes = point_writes + 1;
    end

    always #5 clk = ~clk;

    consensus_mm dut (
        .clk(clk),
        .reset(reset),
        .avs_address(address),
        .avs_read(read),
        .avs_write(write),
        .avs_writedata(writedata),
        .avs_byteenable(byteenable),
        .avs_readdata(readdata),
        .avs_waitrequest(waitrequest)
    );

    task check_read;
        input [5:0] word_index;
        input [31:0] expected;
        begin
            @(negedge clk);
            address = word_index;
            read = 1'b1;
            write = 1'b0;
            #1;
            if (readdata !== expected || waitrequest !== 1'b0) begin
                errors = errors + 1;
                $display("FALHA endereco=%0d esperado=%h lido=%h wait=%b",
                         word_index, expected, readdata, waitrequest);
            end else begin
                $display("OK endereco=%0d lido=%h", word_index, readdata);
            end
            @(posedge clk);
            @(negedge clk);
            read = 1'b0;
        end
    endtask

    task write_word;
        input [5:0] word_index;
        input [31:0] value;
        input [3:0] enables;
        begin
            @(negedge clk);
            address = word_index;
            writedata = value;
            byteenable = enables;
            read = 1'b0;
            write = 1'b1;
            @(negedge clk);
            write = 1'b0;
        end
    endtask

    task load_bus_point;
        input [11:0] point_number;
        input signed [47:0] point_x;
        input signed [15:0] point_y;
        begin
            write_word(19, {20'd0, point_number}, 4'b1111);
            write_word(20, point_x[31:0], 4'b1111);
            write_word(21, {16'd0, point_x[47:32]}, 4'b1111);
            write_word(22, {16'd0, point_y}, 4'b1111);
            write_word(1, 32'd4, 4'b0001);
        end
    endtask

    task wait_bus_result;
        input [31:0] expected_count;
        input expected_uncertain;
        input expected_error;
        integer polls;
        reg [31:0] status;
        begin
            polls = 0;
            status = 0;
            while ((status[1:0] !== 2'b10) && polls < 22000) begin
                @(negedge clk);
                address = 2;
                read = 1;
                write = 0;
                #1;
                status = readdata;
                @(posedge clk);
                @(negedge clk);
                read = 0;
                polls = polls + 1;
            end
            if (status[1:0] !== 2'b10) begin
                errors = errors + 1;
                $display("FALHA: timeout consultando status");
                $stop;
            end
            if (status[3:2] !== {expected_error, expected_uncertain}) begin
                errors = errors + 1;
                $display("FALHA: status final=%h", status);
            end
            check_read(3, expected_count);
        end
    endtask

    task check_bus_decision;
        input [11:0] selected_index;
        input expected_inlier;
        begin
            write_word(23, {20'd0, selected_index}, 4'b1111);
            check_read(24, {30'd0, 1'b1, expected_inlier});
        end
    endtask

    task read_word;
        input [5:0] word_index;
        output [31:0] value;
        begin
            @(negedge clk);
            address = word_index;
            read = 1'b1;
            write = 1'b0;
            #1;
            value = readdata;
            if (waitrequest !== 1'b0) begin
                errors = errors + 1;
                $display("FALHA: espera inesperada na leitura");
            end
            @(posedge clk);
            @(negedge clk);
            read = 1'b0;
        end
    endtask

    initial begin
        errors = 0;
        point_writes = 0;
        previous_writes = 0;
        reset = 1'b1;
        address = 0;
        read = 0;
        write = 0;
        writedata = 0;
        byteenable = 4'b1111;

        @(negedge clk);
        reset = 0;

        check_read(0, 32'h5241_4E53);
        check_read(1, 0);
        write_word(0, 32'hDEAD_BEEF, 4'b1111);
        check_read(0, 32'h5241_4E53);

        for (index = 4; index <= 22; index = index + 1)
            check_read(index, 0);

        // a = 48'h1234_5678_9ABC.
        write_word(4, 32'h5678_9ABC, 4'b1111);
        write_word(5, 32'hFFFF_1234, 4'b1111);
        check_read(4, 32'h5678_9ABC);
        check_read(5, 32'h0000_1234);
        if (dut.coefficient_a !== 48'h1234_5678_9ABC) begin
            errors = errors + 1;
            $display("FALHA: montagem do coeficiente a");
        end

        // b = -1.0 e c = 10.5, com 32 bits fracionarios.
        write_word(6, 32'h0000_0000, 4'b1111);
        write_word(7, 32'h0000_FFFF, 4'b1111);
        write_word(8, 32'h8000_0000, 4'b1111);
        write_word(9, 32'h0000_000A, 4'b1111);
        check_read(6, 32'h0000_0000);
        check_read(7, 32'h0000_FFFF);
        check_read(8, 32'h8000_0000);
        check_read(9, 32'h0000_000A);
        if (dut.coefficient_b !== -48'sd4294967296 ||
            dut.coefficient_c !== 48'sd45097156608) begin
            errors = errors + 1;
            $display("FALHA: montagem dos coeficientes b e c");
        end

        // Altera apenas o byte 2 da palavra inferior de a.
        write_word(4, 32'h00EE_0000, 4'b0100);
        check_read(4, 32'h56EE_9ABC);

        // Altera apenas o byte 1 da palavra superior de a.
        write_word(5, 32'h0000_AA00, 4'b0010);
        check_read(5, 32'h0000_AA34);

        // Os dois bytes superiores desta palavra sao reservados.
        write_word(5, 32'hFFFF_0000, 4'b1100);
        check_read(5, 32'h0000_AA34);

        // Nenhum byte habilitado: escrita sem efeito.
        write_word(4, 32'hFFFF_FFFF, 4'b0000);
        check_read(4, 32'h56EE_9ABC);

        // Escrita em endereco reservado.
        write_word(31, 32'hFFFF_FFFF, 4'b1111);
        check_read(1, 0);
        check_read(4, 32'h56EE_9ABC);

        $display("TESTE: threshold, margem e quantidade");

        // Threshold = 1.0 e margem = 1/1024, com 32 bits fracionarios.
        write_word(10, 32'h0000_0000, 4'b1111);
        write_word(11, 32'hFFFF_0001, 4'b1111);
        write_word(12, 32'h0040_0000, 4'b1111);
        write_word(13, 32'h0000_0000, 4'b1111);
        check_read(10, 32'h0000_0000);
        check_read(11, 32'h0000_0001);
        check_read(12, 32'h0040_0000);
        check_read(13, 32'h0000_0000);
        if (dut.configured_threshold !== 48'sd4294967296 ||
            dut.configured_margin !== 48'sd4194304) begin
            errors = errors + 1;
            $display("FALHA: montagem de threshold ou margem");
        end

        // Atualiza um byte da margem.
        write_word(12, 32'h0080_0000, 4'b0100);
        check_read(12, 32'h0080_0000);

        // Bytes reservados da palavra superior devem continuar zerados.
        write_word(13, 32'hFFFF_0000, 4'b1100);
        check_read(13, 32'h0000_0000);

        write_word(14, 32'd4096, 4'b1111);
        check_read(14, 32'd4096);
        if (dut.configured_point_count !== 13'd4096) begin
            errors = errors + 1;
            $display("FALHA: montagem da quantidade de pontos");
        end

        // Atualizacoes parciais e mascara dos 13 bits.
        write_word(14, 32'h0000_00A5, 4'b0001);
        check_read(14, 32'h0000_10A5);
        write_word(14, 32'h0000_FF00, 4'b0010);
        check_read(14, 32'h0000_1FA5);
        write_word(14, 32'hFFFF_0000, 4'b1100);
        check_read(14, 32'h0000_1FA5);
        write_word(14, 32'h0000_0000, 4'b0000);
        check_read(14, 32'h0000_1FA5);
        write_word(14, 32'hFFFF_FFFF, 4'b1111);
        check_read(14, 32'h0000_1FFF);
        write_word(14, 32'd4096, 4'b1111);
        check_read(14, 32'd4096);

        // Endereco reservado.
        write_word(31, 32'hFFFF_FFFF, 4'b1111);
        check_read(31, 32'd0);

        $display("TESTE: amostra e preparacao de pontos");

        write_word(15, 32'hFFFF_FFFF, 4'b1111);
        check_read(15, 32'd1);
        write_word(15, 32'd0, 4'b0010);
        check_read(15, 32'd1);
        write_word(15, 32'd0, 4'b0001);
        check_read(15, 32'd0);
        write_word(15, 32'd1, 4'b0001);

        write_word(16, 32'hFFFF_F123, 4'b1111);
        write_word(17, 32'hFFFF_F456, 4'b1111);
        write_word(18, 32'hFFFF_F789, 4'b1111);
        check_read(16, 32'h0000_0123);
        check_read(17, 32'h0000_0456);
        check_read(18, 32'h0000_0789);
        if (dut.configured_use_samples !== 1'b1 ||
            dut.configured_sample0 !== 12'h123 ||
            dut.configured_sample1 !== 12'h456 ||
            dut.configured_sample2 !== 12'h789) begin
            errors = errors + 1;
            $display("FALHA: configuracao da amostra");
        end

        // Apenas o byte 1 do primeiro indice.
        write_word(16, 32'h0000_AB00, 4'b0010);
        check_read(16, 32'h0000_0B23);
        write_word(16, 32'hFFFF_0000, 4'b1100);
        check_read(16, 32'h0000_0B23);

        // Ultimo endereco de ponto e coordenadas negativas.
        write_word(19, 32'hFFFF_FFFF, 4'b1111);
        write_word(20, 32'h8000_0000, 4'b1111);
        write_word(21, 32'hFFFF_FFFF, 4'b1111);
        write_word(22, 32'hFFFF_FFFE, 4'b1111);
        check_read(19, 32'h0000_0FFF);
        check_read(20, 32'h8000_0000);
        check_read(21, 32'h0000_FFFF);
        check_read(22, 32'h0000_FFFE);
        if (dut.staged_point_index !== 12'd4095 ||
            dut.staged_x !== -48'sd2147483648 ||
            dut.staged_y !== -16'sd2) begin
            errors = errors + 1;
            $display("FALHA: montagem do ponto");
        end

        write_word(19, 32'h0000_0005, 4'b0001);
        check_read(19, 32'h0000_0F05);
        write_word(22, 32'h0000_0012, 4'b0001);
        check_read(22, 32'h0000_FF12);
        write_word(21, 32'h1234_0000, 4'b1100);
        check_read(21, 32'h0000_FFFF);
        write_word(20, 32'hFFFF_FFFF, 4'b0000);
        check_read(20, 32'h8000_0000);

        $display("TESTE: gravacao de pontos no nucleo");

        // Primeiro grava um ponto conhecido no ultimo endereco.
        write_word(19, 32'd4095, 4'b1111);
        write_word(20, 32'h8000_0000, 4'b1111);
        write_word(21, 32'h0000_FFFF, 4'b1111);
        write_word(22, 32'h0000_FFFE, 4'b1111);
        previous_writes = point_writes;
        write_word(1, 32'h0000_0004, 4'b1111);

        if (dut.core.points_x[4095] !== -48'sd2147483648 ||
            dut.core.points_y[4095] !== -16'sd2 ||
            point_writes != previous_writes + 1) begin
            errors = errors + 1;
            $display("FALHA: gravacao do ponto 4095");
        end else begin
            $display("OK: ponto 4095 gravado uma vez");
        end
        check_read(1, 32'd0);

        // Preparar novas coordenadas nao pode alterar a memoria sozinho.
        write_word(20, 32'h0000_0000, 4'b1111);
        write_word(21, 32'h0000_0001, 4'b1111);
        write_word(22, 32'd7, 4'b1111);
        previous_writes = point_writes;
        repeat (3) @(negedge clk);
        if (dut.core.points_x[4095] !== -48'sd2147483648 ||
            point_writes != previous_writes) begin
            errors = errors + 1;
            $display("FALHA: ponto alterado sem comando");
        end

        // Comando com byte 0 desabilitado ou sem bit 2: ignorado.
        write_word(1, 32'h0000_0004, 4'b0010);
        write_word(1, 32'h0000_0004, 4'b0000);
        write_word(1, 32'h0000_0000, 4'b1111);
        if (dut.core.points_x[4095] !== -48'sd2147483648 ||
            point_writes != previous_writes) begin
            errors = errors + 1;
            $display("FALHA: comando de gravacao indevido");
        end

        // Agora confirma a sobrescrita do mesmo endereco.
        write_word(1, 32'h0000_0004, 4'b0001);
        if (dut.core.points_x[4095] !== 48'sd4294967296 ||
            dut.core.points_y[4095] !== 16'sd7 ||
            point_writes != previous_writes + 1) begin
            errors = errors + 1;
            $display("FALHA: sobrescrita do ponto 4095");
        end

        // Grava o primeiro endereco e confere isolamento.
        write_word(19, 32'd0, 4'b1111);
        write_word(20, 32'h8000_0000, 4'b1111);
        write_word(21, 32'h0000_000A, 4'b1111);
        write_word(22, 32'd2, 4'b1111);
        previous_writes = point_writes;
        write_word(1, 32'h0000_0004, 4'b1111);
        if (dut.core.points_x[0] !== 48'sd45097156608 ||
            dut.core.points_y[0] !== 16'sd2 ||
            dut.core.points_x[4095] !== 48'sd4294967296 ||
            point_writes != previous_writes + 1) begin
            errors = errors + 1;
            $display("FALHA: gravacao do ponto 0 ou isolamento");
        end else begin
            $display("OK: ponto 0 gravado e ponto 4095 preservado");
        end

        // Reset deve bloquear uma tentativa de comando.
        previous_writes = point_writes;
        @(negedge clk);
        reset = 1;
        address = 1;
        writedata = 32'h0000_0004;
        byteenable = 4'b1111;
        write = 1;
        @(negedge clk);
        reset = 0;
        write = 0;
        if (point_writes != previous_writes ||
            dut.core.points_x[0] !== 48'sd45097156608) begin
            errors = errors + 1;
            $display("FALHA: comando durante reset");
        end

        // Reset tem prioridade sobre escrita.
        @(negedge clk);
        reset = 1;
        address = 4;
        writedata = 32'hFFFF_FFFF;
        byteenable = 4'b1111;
        write = 1;
        @(negedge clk);
        reset = 0;
        write = 0;

        for (index = 4; index <= 22; index = index + 1)
            check_read(index, 0);

        check_read(0, 32'h5241_4E53);

        #1;
        if (readdata !== 0) begin
            errors = errors + 1;
            $display("FALHA: resposta com read desativado");
        end

        $display("TESTE: iniciar e consultar avaliacao pelo barramento");

        // Modelo x = 0.5*y*y - y + 10.5; threshold = 1.
        write_word(4, 32'h8000_0000, 4'b1111);
        write_word(5, 32'd0, 4'b1111);
        write_word(6, 32'd0, 4'b1111);
        write_word(7, 32'h0000_FFFF, 4'b1111);
        write_word(8, 32'h8000_0000, 4'b1111);
        write_word(9, 32'd10, 4'b1111);
        write_word(10, 32'd0, 4'b1111);
        write_word(11, 32'd1, 4'b1111);
        write_word(12, 32'd0, 4'b1111);
        write_word(13, 32'd0, 4'b1111);
        write_word(14, 32'd5, 4'b1111);
        write_word(15, 32'd0, 4'b1111);

        load_bus_point(0, 48'sd45097156608, 2);
        load_bus_point(1, 48'sd42949672960, 2);
        load_bus_point(2, 48'sd47244640256, 2);
        load_bus_point(3, 48'sd40802189312, 2);
        load_bus_point(4, 48'sd49392123904, 2);

        check_read(2, 0);
        check_read(3, 0);
        write_word(1, 32'd1, 4'b0001);
        check_read(2, 1);
        wait_bus_result(3, 1'b1, 1'b0);
        $display("OK: primeira avaliacao pela Avalon-MM");

        // Reutiliza pontos com c = 11.5.
        write_word(9, 32'd11, 4'b1111);
        write_word(1, 32'd1, 4'b0001);
        wait_bus_result(2, 1'b1, 1'b0);

        // Inclui os indices 0, 2 e 4. O ponto no limiar e da amostra.
        write_word(15, 32'd1, 4'b1111);
        write_word(16, 32'd0, 4'b1111);
        write_word(17, 32'd2, 4'b1111);
        write_word(18, 32'd4, 4'b1111);
        write_word(1, 32'd1, 4'b0001);
        wait_bus_result(3, 1'b0, 1'b0);

        $display("TESTE: rejeicao de configuracoes invalidas");

        write_word(11, 32'd0, 4'b1111); // threshold zero
        write_word(1, 32'd1, 4'b0001);
        check_read(2, 32'hA);
        check_read(3, 3);
        write_word(11, 32'd1, 4'b1111);

        write_word(14, 32'd4097, 4'b1111);
        write_word(1, 32'd1, 4'b0001);
        check_read(2, 32'hA);
        write_word(14, 32'd5, 4'b1111);

        write_word(17, 32'd0, 4'b1111); // indice duplicado
        write_word(1, 32'd1, 4'b0001);
        check_read(2, 32'hA);
        write_word(17, 32'd2, 4'b1111);

        write_word(18, 32'd5, 4'b1111); // indice fora do conjunto
        write_word(1, 32'd1, 4'b0001);
        check_read(2, 32'hA);
        write_word(18, 32'd4, 4'b1111);

        write_word(12, 32'd0, 4'b1111);
        write_word(13, 32'h0000_FFFF, 4'b1111); // margem negativa
        write_word(1, 32'd1, 4'b0001);
        check_read(2, 32'hA);
        write_word(13, 32'd0, 4'b1111);

        write_word(1, 32'd3, 4'b0001); // dois comandos simultaneos
        check_read(2, 32'hA);
        write_word(1, 32'd1, 4'b0010); // byte do comando desabilitado
        check_read(2, 32'hA);
        write_word(1, 32'd0, 4'b0001); // no-op preserva o erro
        check_read(2, 32'hA);

        $display("TESTE: protecao durante processamento pelo barramento");

        write_word(15, 32'd0, 4'b1111);
        write_word(9, 32'd10, 4'b1111);
        write_word(1, 32'd1, 4'b0001);
        check_read(2, 1);

        // Prepara sobrescrita do ponto 0 durante busy.
        write_word(19, 32'd0, 4'b1111);
        write_word(20, 32'd0, 4'b1111);
        write_word(21, 32'd0, 4'b1111);
        previous_writes = point_writes;
        write_word(1, 32'd4, 4'b0001);
        write_word(1, 32'd1, 4'b0001);
        wait_bus_result(3, 1'b1, 1'b1);
        if (point_writes != previous_writes ||
            dut.core.points_x[0] !== 48'sd45097156608) begin
            errors = errors + 1;
            $display("FALHA: comando durante busy alterou pontos");
        end

        // CLEAR reinicia o nucleo e limpa erro, sem apagar configuracoes.
        write_word(1, 32'd2, 4'b0001);
        check_read(2, 0);
        check_read(3, 0);
        check_read(9, 10);
        write_word(1, 32'd1, 4'b0001);
        write_word(1, 32'd2, 4'b0001);
        check_read(2, 0);
        check_read(3, 0);

        // Recuperacao depois de abortar: os pontos permanecem na memoria.
        write_word(9, 32'd11, 4'b1111);
        write_word(1, 32'd1, 4'b0001);
        wait_bus_result(2, 1'b1, 1'b0);

        // Conjunto vazio, com amostra desabilitada.
        write_word(14, 32'd0, 4'b1111);
        write_word(1, 32'd1, 4'b0001);
        wait_bus_result(0, 1'b0, 1'b0);

        // Status e contagem sao somente leitura.
        write_word(2, 32'hFFFF_FFFF, 4'b1111);
        write_word(3, 32'hFFFF_FFFF, 4'b1111);
        check_read(2, 2);
        check_read(3, 0);

        $display("TESTE: leitura das decisoes pela Avalon-MM");

        // A ultima avaliacao estava vazia.
        write_word(23, 0, 4'b1111);
        check_read(24, 0);

        // Restaura modelo e conjunto de cinco pontos.
        write_word(4, 32'h8000_0000, 4'b1111);
        write_word(5, 0, 4'b1111);
        write_word(6, 0, 4'b1111);
        write_word(7, 32'hFFFF, 4'b1111);
        write_word(8, 32'h8000_0000, 4'b1111);
        write_word(9, 10, 4'b1111);
        write_word(10, 0, 4'b1111);
        write_word(11, 1, 4'b1111);
        write_word(12, 0, 4'b1111);
        write_word(13, 0, 4'b1111);
        write_word(14, 5, 4'b1111);
        write_word(15, 0, 4'b1111);

        load_bus_point(0, 48'sd45097156608, 2);
        load_bus_point(1, 48'sd42949672960, 2);
        load_bus_point(2, 48'sd47244640256, 2);
        load_bus_point(3, 48'sd40802189312, 2);
        load_bus_point(4, 48'sd49392123904, 2);

        write_word(1, 1, 4'b0001);
        write_word(23, 1, 4'b1111);
        check_read(24, 0); // consulta durante busy
        wait_bus_result(3, 1'b1, 1'b0);

        check_bus_decision(0, 1'b1);
        check_bus_decision(1, 1'b1);
        check_bus_decision(2, 1'b1);
        check_bus_decision(3, 1'b0);
        check_bus_decision(4, 1'b0);

        // Alterar a quantidade configurada nao altera o tamanho do resultado.
        write_word(14, 1, 4'b1111);
        check_bus_decision(2, 1'b1);
        check_bus_decision(4, 1'b0);
        write_word(14, 4096, 4'b1111);
        write_word(23, 5, 4'b1111);
        check_read(24, 0);
        write_word(23, 4095, 4'b1111);
        check_read(24, 0);

        // Leitura imediata apos mudar o indice: VALID deve estar baixo.
        @(negedge clk);
        address = 23;
        writedata = 0;
        byteenable = 4'b1111;
        write = 1;
        read = 0;
        @(negedge clk);
        write = 0;
        address = 24;
        read = 1;
        #1;
        if (readdata !== 0) begin
            errors = errors + 1;
            $display("FALHA: resposta antiga exposta apos troca de indice");
        end
        @(posedge clk);
        @(negedge clk);
        #1;
        if (readdata !== 32'd3) begin
            errors = errors + 1;
            $display("FALHA: decisao nao ficou valida apos leitura da RAM");
        end
        read = 0;

        // Escritas parciais no indice e mascara de 12 bits.
        write_word(23, 32'hFFFF_FFFF, 4'b1111);
        check_read(23, 32'hFFF);
        write_word(23, 0, 4'b0001);
        check_read(23, 32'hF00);
        write_word(23, 0, 4'b0010);
        check_read(23, 0);
        write_word(23, 32'hFFFF_0000, 4'b1100);
        check_read(23, 0);
        write_word(23, 32'hFFF, 4'b0000);
        check_read(23, 0);
        check_read(24, 3);

        // O registrador de decisao e somente leitura.
        write_word(24, 0, 4'b1111);
        check_read(24, 3);

        // Nova avaliacao deve substituir todas as decisoes.
        write_word(14, 5, 4'b1111);
        write_word(9, 11, 4'b1111);
        write_word(1, 1, 4'b0001);
        check_read(24, 0);
        wait_bus_result(2, 1'b1, 1'b0);
        check_bus_decision(0, 1'b0);
        check_bus_decision(1, 1'b0);
        check_bus_decision(2, 1'b1);
        check_bus_decision(3, 1'b0);
        check_bus_decision(4, 1'b1);

        // Carregar pontos invalida as decisoes da avaliacao anterior.
        load_bus_point(0, 48'sd45097156608, 2);
        check_read(24, 0);
        repeat (3) @(negedge clk);
        check_read(24, 0);

        write_word(1, 1, 4'b0001);
        wait_bus_result(2, 1'b1, 1'b0);
        check_bus_decision(4, 1'b1);

        write_word(1, 2, 4'b0001);
        check_read(24, 0);

        // Reset global reinicia o indice e invalida o resultado.
        @(negedge clk);
        reset = 1;
        @(negedge clk);
        reset = 0;
        check_read(23, 0);
        check_read(24, 0);
        check_read(2, 0);

        $display("TESTE: imagem real pela Avalon-MM: %0s", IMAGE_NAME);

        if (IMAGE_ID < 0 || IMAGE_ID > 5) begin
            $display("FALHA: IMAGE_ID fora da faixa 0..5");
            $stop;
        end

        $readmemh({VECTOR_DIR, "points.hex"}, real_points);
        $readmemh({VECTOR_DIR, "model.hex"}, real_model);
        $readmemh({VECTOR_DIR, "expected_reference.hex"}, real_reference);
        $readmemh({VECTOR_DIR, "expected_fixed.hex"}, real_fixed);

        for (index = 0; index < 4; index = index + 1) begin
            if ((^real_model[index]) === 1'bx) begin
                $display("FALHA: arquivo de coeficientes invalido");
                $stop;
            end
        end

        reference_a = real_model[0];
        reference_b = real_model[1];
        reference_c = real_model[2];
        reference_t = real_model[3];
        reference_count = 0;
        expected_uncertainty = 0;

        previous_writes = point_writes;
        for (index = 0; index < REAL_POINTS; index = index + 1) begin
            if ((^real_points[index]) === 1'bx ||
                (real_reference[index] !== 1'b0 && real_reference[index] !== 1'b1) ||
                (real_fixed[index] !== 1'b0 && real_fixed[index] !== 1'b1)) begin
                $display("FALHA: arquivo de pontos ou decisoes invalido, indice=%0d", index);
                $stop;
            end

            if (real_reference[index] !== real_fixed[index]) begin
                errors = errors + 1;
                $display("FALHA: referencia diverge do ponto fixo, indice=%0d", index);
            end
            if (real_reference[index])
                reference_count = reference_count + 1;

            reference_x = real_points[index][63:16];
            reference_y = real_points[index][15:0];
            reference_ay = reference_a * reference_y + reference_b;
            reference_prediction = reference_ay * reference_y + reference_c;
            reference_dx = reference_x - reference_prediction;
            if (reference_dx == reference_t || reference_dx == -reference_t)
                expected_uncertainty = 1'b1;

            load_bus_point(index, reference_x, reference_y);
        end

        if (point_writes != previous_writes + REAL_POINTS) begin
            errors = errors + 1;
            $display("FALHA: quantidade de comandos de carga");
        end

        // Configura todo o modelo pelas palavras Avalon-MM.
        for (index = 0; index < 4; index = index + 1) begin
            write_word(4 + 2 * index, real_model[index][31:0], 4'b1111);
            write_word(5 + 2 * index, {16'd0, real_model[index][47:32]}, 4'b1111);
        end
        write_word(12, 0, 4'b1111);
        write_word(13, 0, 4'b1111);
        write_word(14, REAL_POINTS, 4'b1111);
        write_word(15, 0, 4'b1111);
        write_word(1, 1, 4'b0001);

        wait_bus_result(reference_count, expected_uncertainty, 1'b0);

        // Consulta todas as decisoes, com espera limitada pelo bit VALID.
        for (index = 0; index < REAL_POINTS; index = index + 1) begin
            write_word(23, index, 4'b1111);
            decision_value = 0;
            read_attempts = 0;
            while (decision_value[1] !== 1'b1 && read_attempts < 8) begin
                read_word(24, decision_value);
                read_attempts = read_attempts + 1;
            end

            if (decision_value !== {30'd0, 1'b1, real_reference[index]}) begin
                errors = errors + 1;
                $display("FALHA: decisao pela Avalon-MM, indice=%0d valor=%h",
                         index, decision_value);
            end
        end

        $display("BUS_IMAGE: %0s pontos=%0d inliers_esperados=%0d",
                 IMAGE_NAME, REAL_POINTS, reference_count);

        $display("Total GERAL de falhas: %0d", errors);
        $stop;
    end
endmodule
